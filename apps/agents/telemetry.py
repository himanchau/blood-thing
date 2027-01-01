"""Read-only desktop agent counters. Never return raw paths, events or tool input."""

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import time
from contextlib import closing
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ACTIVITY = {
    "Read": "Reading files",
    "Edit": "Editing files",
    "Write": "Writing files",
    "Bash": "Running a command",
    "Grep": "Searching code",
    "Glob": "Finding files",
    "WebSearch": "Searching the web",
    "Agent": "Delegating work",
    "apply_patch": "Editing files",
    "exec_command": "Running a command",
    "exec": "Using tools",
    "spawn_agent": "Delegating work",
}
CLAUDE_STATUS = {
    "idle": "Idle",
    "busy": "Working",
    "working": "Working",
    "running": "Working",
    "waiting": "Waiting",
    "blocked": "Waiting",
    "waiting_for_input": "Waiting",
}
CODEX_STATUS = {
    "task_complete": "Complete",
    "turn_aborted": "Stopped",
    "task_started": "Working",
}
CLAUDE_EVENT = re.compile(r'"type"\s*:\s*"(assistant|cost-state)"')
CODEX_EVENT = re.compile(
    r'"type"\s*:\s*"(token_count|task_started|task_complete|turn_aborted|function_call|custom_tool_call)"'
)


def text(value):
    return value if isinstance(value, str) else ""


def obj(value):
    return value if isinstance(value, dict) else {}


def count(value):
    return value if type(value) is int and 0 <= value < 2**53 else None


def safe(value, length):
    value = text(value)
    if re.search(r"https?:|Bearer |\bsk-|[\w-]{48}", value, re.IGNORECASE | re.ASCII):
        return ""
    return re.sub(r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069\ud800-\udfff]", " ", value).strip()[
        :length
    ]


def channel_id(agent, ident):
    digest = hashlib.sha256((agent + ident).encode()).hexdigest()
    return "agent:" + digest[:24]


def compact(n):
    """English compact notation, four significant digits, including unit rollovers."""
    if n is None:
        return "—"
    if n < 1000:
        return str(n)
    rounded = Decimal(n).quantize(Decimal(1).scaleb(len(str(n)) - 4), rounding=ROUND_HALF_UP)
    exponent = min(4, rounded.adjusted() // 3)
    digits = f"{rounded.scaleb(-3 * exponent):,f}"
    return (digits.rstrip("0").rstrip(".") if "." in digits else digits) + " KMBT"[exponent]


def tail(path, limit, *, whole=False, private=False):
    """Bounded, nonblocking file read. Never parse a truncated first record."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    if path.is_symlink():
        return ""
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or (whole and st.st_size > limit):
            return ""
        if private and (st.st_mode & 0o077 or st.st_uid != os.getuid()):
            return ""
        offset = max(0, st.st_size - limit)
        if offset:
            os.lseek(fd, offset, os.SEEK_SET)
        data = os.read(fd, min(st.st_size, limit))
        return (data.partition(b"\n")[2] if offset else data).decode("utf-8", "replace")
    finally:
        os.close(fd)


def events(root, path, match):
    try:
        if path.suffix != ".jsonl" or not path.resolve(strict=True).is_relative_to(
            root.resolve(strict=True)
        ):
            return
        lines = tail(path, 512 * 1024).split("\n")
    except (OSError, ValueError, RuntimeError):
        return
    for line in reversed(lines):
        if match.search(line):
            try:
                yield obj(json.loads(line))
            except (ValueError, RecursionError):
                continue


def codex(home, now):
    base = home / ".codex"
    db = base / "state_5.sqlite"
    if db.is_symlink() or not db.is_file():
        return []
    # Open in read-only mode while retaining visibility of uncheckpointed WAL records.
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT id,name,cwd,rollout_path,updated_at,tokens_used,git_branch
               FROM threads WHERE archived=0 AND source IN ('vscode','cli','app-server')
               AND updated_at>=? ORDER BY updated_at DESC LIMIT 8""",
            (now // 1000 - 86400,),
        ).fetchall()
    sessions = []
    for row in rows:
        if not text(row["id"]) or count(row["updated_at"]) is None:
            continue
        state = action = None
        info = {}
        path = Path(text(row["rollout_path"]))
        for e in events(base / "sessions", path, CODEX_EVENT):
            payload = obj(e.get("payload"))
            kind = text(payload.get("type"))
            if e.get("type") == "event_msg":
                if kind == "token_count" and not info:
                    info = obj(payload.get("info"))
                if kind in CODEX_STATUS and not state:
                    state = CODEX_STATUS[kind]
            elif e.get("type") == "response_item" and action is None and not state:
                if kind in ("function_call", "custom_tool_call"):
                    action = ACTIVITY.get(text(payload.get("name")), "")
            if state and info:
                break
        at = row["updated_at"] * 1000
        status = state or ("Active" if now - at < 120000 else "Recent")
        last = obj(info.get("last_token_usage"))
        total = count(obj(info.get("total_token_usage")).get("total_tokens"))
        sessions.append(
            {
                "agent": "Codex",
                "id": row["id"],
                "at": at,
                "cwd": text(row["cwd"]),
                "name": row["name"],
                "branch": row["git_branch"],
                "status": status,
                "activity": action if status in ("Working", "Active") else None,
                "ctx": count(last.get("total_tokens")),
                "limit": count(info.get("model_context_window")),
                "output": count(last.get("output_tokens")),
                "total": count(row["tokens_used"]) if total is None else total,
            }
        )
    return sessions


def live_claude(pid, start):
    try:
        os.kill(pid, 0)
        if not start:
            return True
        actual = subprocess.check_output(
            ["/bin/ps", "-p", str(pid), "-o", "lstart="],
            env={"TZ": "UTC", "LC_ALL": "C"},
            text=True,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=0.1,
        ).strip()
        if actual == start:
            return True
        stamp = dt.datetime.strptime(actual, "%a %b %d %H:%M:%S %Y").replace(tzinfo=dt.timezone.utc)
        return stamp == dt.datetime.fromisoformat(text(start))
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def claude(home, alive):
    base = home / ".claude"
    sessions = []
    for path in sorted((base / "sessions").glob("*.json"))[:256]:
        try:
            item = obj(json.loads(tail(path, 32768, whole=True)))
        except (OSError, ValueError, RecursionError):
            continue
        pid = count(item.get("pid"))
        ident, cwd = text(item.get("sessionId")), text(item.get("cwd"))
        if (
            not pid
            or pid > 2147483647
            or not os.path.isabs(cwd)
            or not re.fullmatch("[0-9a-fA-F-]{36}", ident)
        ):
            continue
        if alive(pid, item.get("procStart")):
            sessions.append(
                {
                    "agent": "Claude Code",
                    "id": ident,
                    "at": count(item.get("updatedAt")) or 0,
                    "cwd": cwd,
                    "name": item.get("name"),
                    "status": CLAUDE_STATUS.get(text(item.get("status")), "Open"),
                }
            )
    sessions = sorted(sessions, key=lambda s: -s["at"])[:12]
    projects = base / "projects"
    for session in sessions:
        path = projects / re.sub("[^a-zA-Z0-9]", "-", session["cwd"]) / (session["id"] + ".jsonl")
        snapshot = None
        for event in events(projects, path, CLAUDE_EVENT):
            if event.get("type") == "cost-state" and snapshot is None:
                # A cumulative record is current only if newer than the last response.
                snapshot = obj(event.get("modelUsage"))
                session["total"] = (
                    sum(
                        count(obj(model).get(key)) or 0
                        for model in snapshot.values()
                        for key in (
                            "inputTokens",
                            "outputTokens",
                            "cacheReadInputTokens",
                            "cacheCreationInputTokens",
                        )
                    )
                    or None
                )
            message = obj(event.get("message"))
            usage = obj(message.get("usage"))
            if event.get("type") != "assistant" or not usage:
                continue
            session["ctx"] = sum(
                count(usage.get(key)) or 0
                for key in (
                    "input_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
            )
            session["output"] = count(usage.get("output_tokens"))
            session["branch"] = event.get("gitBranch")
            content = message.get("content")
            if session["status"] == "Working" and isinstance(content, list):
                for part in reversed(content):
                    if obj(part).get("type") == "tool_use":
                        session["activity"] = ACTIVITY.get(text(part.get("name")))
                        break
            break
    return sessions


def git_branch(cwd):
    if not os.path.isabs(cwd):
        return ""

    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "--no-optional-locks", "-C", cwd, *args],
            text=True,
            timeout=0.1,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ).strip()

    try:
        try:
            return git("symbolic-ref", "--short", "-q", "HEAD")
        except subprocess.CalledProcessError as e:
            if e.returncode == 1:
                return "Detached " + git("rev-parse", "--short", "HEAD")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return ""


def desktop_channels(
    *, project_label=lambda _: "", home=None, now=None, alive=live_claude, branch=git_branch
):
    home = Path.home() if home is None else Path(home)
    now = time.time_ns() // 1000000 if now is None else now
    sessions, channels = [], []
    try:
        sessions.extend(codex(home, now))
    except (OSError, sqlite3.Error, ValueError):
        pass
    try:
        sessions.extend(claude(home, alive))
    except (OSError, ValueError):
        pass
    branches, seen = {}, set()
    for s in sorted(sessions, key=lambda row: -row["at"]):
        ident = channel_id(s["agent"], s["id"])
        if ident in seen:
            continue
        seen.add(ident)
        label = safe(project_label(ident), 18)
        cwd = str(ROOT) if label else s["cwd"]
        if cwd not in branches:
            branches[cwd] = branch(cwd)
        repo = label or safe(Path(cwd).name, 18)
        ref = safe(branches[cwd], 36)
        recorded = "" if label else safe(s.get("branch"), 32)
        subtitle = (
            f"Branch · {ref}"
            if ref
            else f"Last branch · {recorded}"
            if recorded
            else "No Git branch"
        )
        ctx, limit, total, output = (s.get(k) for k in ("ctx", "limit", "total", "output"))
        turn = ctx + output if ctx is not None and output is not None else None
        channels.append(
            {
                "id": ident,
                "label": s["agent"],
                "title": safe(s["name"], 48) or repo or s["agent"],
                "subtitle": subtitle,
                "command": False,
                "status": "   ·   ".join(filter(None, [s["status"], s.get("activity"), repo])),
                "description": (
                    f"{total:,} tokens total"
                    if total is not None
                    else f"{ctx:,} input tokens incl. cache"
                    if ctx is not None
                    else "Usage pending"
                ),
                "metrics": [
                    f"{(200 * ctx + limit) // (2 * limit)}% context"
                    if ctx is not None and limit
                    else compact(ctx) + " ctx",
                    compact(total) + " tokens"
                    if total is not None
                    else compact(turn) + " last turn",
                    f"{compact(ctx)} / {compact(limit)}" if limit else compact(output) + " output",
                ],
            }
        )
    return channels
