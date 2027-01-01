"""Local terminal actions and opt-in counters for the Blood Agents app."""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# -I removes the script directory. Only import code from this checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from telemetry import ROOT, channel_id, count, desktop_channels, obj, safe, tail, text

LOCAL = ROOT / ".local"
LABELS = {"claude": "Claude Code", "codex": "Codex", "opencode": "OpenCode"}
TTY = re.compile("/dev/ttys[0-9]{1,6}")
SURFACE = re.compile("[a-zA-Z0-9_-]{1,75}")

# Keep paths and external strings out of executable script text. Focus requires
# both the terminal ID and the original process, even after enumeration.
LIST = """set separatorChar to ASCII character 9
if application "Ghostty" is not running then return ""
tell application "Ghostty"
  set resultText to ""
  repeat with pane in terminals
    try
      set sid to id of pane as text
      set processID to pid of pane as text
      set ttyName to tty of pane as text
      set cwd to working directory of pane as text
      if cwd contains linefeed or cwd contains return or cwd contains tab then set cwd to ""
      set resultText to resultText & sid & separatorChar & processID & separatorChar & ttyName & separatorChar & cwd & linefeed
    end try
  end repeat
  return resultText
end tell"""
GHOSTTY = """on run argv
  set targetID to item 1 of argv
  set expectedPID to item 2 of argv
  if application "Ghostty" is not running then error "Session closed"
  tell application "Ghostty"
    set targetPane to terminal id targetID
    if (id of targetPane as text) is not targetID then error "Session closed"
    if (pid of targetPane as text) is not expectedPID then error "Session changed"
    focus targetPane
    activate
  end tell
end run"""
TERMINAL = """on run argv
  set targetTTY to item 1 of argv
  if application "Terminal" is not running then error "Session closed"
  tell application "Terminal"
    repeat with win in windows
      repeat with pane in tabs of win
        if tty of pane is targetTTY then
          set selected tab of win to pane
          set miniaturized of win to false
          set index of win to 1
          activate
          return
        end if
      end repeat
    end repeat
  end tell
  error "Session closed"
end run"""


def run(command, args, timeout=0.6):
    try:
        output = subprocess.check_output(
            [command, *args],
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if len(output) <= 256 * 1024:
            return output.decode("utf-8", "replace").rstrip()
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def record(path):
    try:
        return obj(json.loads(tail(path, 4096, whole=True, private=True)))
    except (OSError, ValueError, RecursionError):
        return {}


def save(path, payload):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        try:
            json.dump(payload, tmp)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def bounded(value, limit):
    name = safe(value, limit + 1)
    return name if len(name) <= limit else name[: limit - 1] + "…"


def valid_pid(value):
    return type(value) is int and 0 < value <= 2147483647


def terminals(base, enabled, execute):
    rows = []
    failed = False
    if enabled:
        raw = execute("/usr/bin/osascript", ["-e", LIST], 1)
        failed = raw is None
        for line in (raw or "").splitlines():
            parts = line.split("\t")
            if len(parts) not in (3, 4):
                continue
            sid, pid, tty = parts[:3]
            cwd = parts[3] if len(parts) == 4 else ""
            if not SURFACE.fullmatch(sid) or not TTY.fullmatch(tty):
                continue
            if not re.fullmatch("[1-9][0-9]{0,9}", pid) or not valid_pid(int(pid)):
                continue
            rows.append(
                {
                    "id": f"g:{sid}:{pid}",
                    "pid": int(pid),
                    "tty": tty,
                    "cwd": cwd,
                    "project": Path(cwd).name,
                    "host": "Ghostty",
                }
            )
            if len(rows) == 64:
                break
    for file in sorted((base / "sessions").glob("*.json")):
        if len(rows) == 64:
            break
        if not re.fullmatch(r"[0-9]+\.json", file.name):
            continue
        entry = record(file)
        command, pid, tty = text(entry.get("command")), entry.get("pid"), text(entry.get("tty"))
        if command not in LABELS or not valid_pid(pid) or not TTY.fullmatch(tty):
            continue
        rows.append(
            {
                "id": f"t:{Path(tty).name}:{pid}",
                "pid": pid,
                "tty": tty,
                "cwd": "",
                "command": command,
                "project": entry.get("project"),
                "host": "Terminal",
            }
        )
    return rows, failed


def processes(ttys, execute):
    # Never ask ps for arguments, environment or titles.
    if not ttys:
        return {}
    output = execute(
        "/bin/ps", ["-t", ",".join(Path(t).name for t in ttys), "-o", "pid=,ppid=,tty=,comm="]
    )
    table = {}
    for line in (output or "").splitlines():
        m = re.fullmatch(r"\s*(\d+)\s+(\d+)\s+(ttys\d+)\s+(.+)", line)
        if m:
            pid, parent, tty, name = m.groups()
            table[int(pid)] = {
                "pid": int(pid),
                "parent": int(parent),
                "tty": "/dev/" + tty,
                "name": Path(name).name.lower(),
            }
    return table


def ancestors(table, pid, tty):
    for _ in range(12):
        row = table.get(pid)
        if not row or row["tty"] != tty:
            return
        yield row
        pid = row["parent"]


def session_agent(session, table):
    for row in table.values():
        if row["name"] not in LABELS or row["tty"] != session["tty"]:
            continue
        if any(a["pid"] == session["pid"] for a in ancestors(table, row["pid"], session["tty"])):
            return row
    return {}


def pct(value):
    if type(value) in (int, float) and 0 <= value <= 100:
        return int(value + 0.5)
    return None


def plus(*values):
    if all(count(x) is not None for x in values):
        return count(sum(values))
    return None


def usage(provider, event):
    """Only published counters. No guessed model limits or duplicate cache totals."""
    event = obj(event)
    tokens = context = None
    if provider == "claude":
        window = obj(event.get("context_window"))
        tokens = plus(window.get("total_input_tokens"), window.get("total_output_tokens"))
        context = pct(window.get("used_percentage"))
    elif provider == "codex":
        info = obj(obj(event.get("params", event)).get("tokenUsage"))
        tokens = count(obj(info.get("total")).get("totalTokens"))
        last = count(obj(info.get("last")).get("totalTokens"))
        limit = count(info.get("modelContextWindow"))
        if limit and last is not None:
            context = pct(100 * last / limit)
    elif provider == "opencode":
        info = obj(obj(event.get("properties")).get("info"))
        if event.get("type") != "message.updated" or info.get("role") != "assistant":
            return None
        data = obj(info.get("tokens"))
        tokens = count(data.get("total"))
        if tokens is None:
            cache = obj(data.get("cache"))
            tokens = plus(
                data.get("input"),
                data.get("output"),
                data.get("reasoning"),
                cache.get("read"),
                cache.get("write"),
            )
    if tokens is None and context is None:
        return None
    return {"tokens": tokens, "context": context}


def gauge(base, tty):
    return base / "relay" / (Path(tty).name + ".json")


def meter(provider, event, *, base=LOCAL, execute=run, now=None, pid=None):
    data = usage(provider, event)
    if not data:
        return None
    pid = os.getpid() if pid is None else pid
    tty = "/dev/" + (execute("/bin/ps", ["-p", str(pid), "-o", "tty="]) or "").strip()
    if not TTY.fullmatch(tty):
        return None
    for parent in ancestors(processes([tty], execute), pid, tty):
        if parent["name"] == provider:
            stamp = time.time_ns() // 1000000 if now is None else now
            save(gauge(base, tty), dict(data, at=stamp, pid=parent["pid"], provider=provider))
            return data
    return None


def readings(tty, agent, base, now):
    if not agent:
        return []
    data = record(gauge(base, tty))
    stamp = count(data.get("at"))
    if (
        data.get("pid") != agent["pid"]
        or data.get("provider") != agent["name"]
        or stamp is None
        or not 0 <= now - stamp <= 300000
    ):
        return []
    stats = []
    if pct(data.get("context")) is not None:
        stats.append(f"{pct(data['context'])}% context")
    if count(data.get("tokens")) is not None:
        stats.append(f"{data['tokens']:,} tokens")
    return stats


def channels(*, base=LOCAL, execute=run, enabled=False, now=None):
    now = time.time_ns() // 1000000 if now is None else now
    rows, failed = terminals(base, enabled, execute)
    table = processes([s["tty"] for s in rows], execute)
    items, branches, seen = [], {}, set()
    stop = time.monotonic() + 0.4
    for row in rows:
        if row["id"] in seen:
            continue
        pid, tty, host = row["pid"], row["tty"], row["host"]
        if host == "Terminal" and table.get(pid, {}).get("tty") != tty:
            continue
        seen.add(row["id"])
        agent = session_agent(row, table)
        cwd = row["cwd"]
        if cwd.startswith("/") and cwd not in branches and time.monotonic() < stop:
            args = ["--no-optional-locks", "-C", cwd]
            name = execute(
                "/usr/bin/git", [*args, "symbolic-ref", "--quiet", "--short", "HEAD"], 0.12
            )
            branches[cwd] = ""
            if name:
                branch = bounded(name, 36)
                if branch:
                    branches[cwd] = "Branch · " + branch
            elif time.monotonic() < stop:
                commit = execute(
                    "/usr/bin/git", [*args, "rev-parse", "--verify", "--short", "HEAD"], 0.12
                )
                if re.fullmatch("[a-f0-9]{4,64}", commit or ""):
                    branches[cwd] = "Detached · " + commit
        terminal = Path(tty).name
        items.append(
            {
                "id": row["id"],
                "label": LABELS.get(agent.get("name", row.get("command")), host),
                "title": bounded(row["project"], 38) or host,
                "command": True,
                "status": host,
                "subtitle": branches.get(cwd) or f"{host} · {terminal}",
                "description": f"{host} · {terminal} · PID {pid}",
                "metrics": [terminal, *readings(tty, agent, base, now)],
            }
        )
    return items or [
        {
            "id": "empty",
            "label": "Agent sessions",
            "command": False,
            "metrics": [],
            "title": "Ghostty unavailable" if failed else "No sessions",
            "subtitle": "Check macOS Automation permissions"
            if failed
            else "Open a terminal to begin",
            "description": "See docs/relay.md on your Mac",
        }
    ]


def focus(ident, *, execute=run, enabled=False):
    match = re.fullmatch(r"([gt]):([a-zA-Z0-9_-]{1,75}):([1-9][0-9]{0,9})", ident)
    if not match or not valid_pid(int(match[3])):
        return False
    kind, target, pid = match.groups()
    if kind == "g":
        return enabled and execute("/usr/bin/osascript", ["-e", GHOSTTY, target, pid]) is not None
    tty = "/dev/" + target
    if not TTY.fullmatch(tty) or processes([tty], execute).get(int(pid), {}).get("tty") != tty:
        return False
    return execute("/usr/bin/osascript", ["-e", TERMINAL, tty]) is not None


def main(args, base=LOCAL):
    if not args or len(args) > 2:
        return 2
    action = args[0]
    arg = args[1] if len(args) == 2 else ""
    enabled = os.environ.get("BLOOD_THING_GHOSTTY") == "1"

    def project_file(ident):
        return base / "projects" / (ident[6:] + ".json")

    if action == "project":
        thread = os.environ.get("CODEX_THREAD_ID")
        if not thread or not arg.strip() or len(arg) > 18:
            print(
                "Run in a Codex thread with a project name (1–18 characters) or --clear",
                file=sys.stderr,
            )
            return 2
        path = project_file(channel_id("Codex", thread))
        if arg == "--clear":
            path.unlink(missing_ok=True)
        else:
            save(path, {"label": arg})
    elif action in ("agents", "list"):
        rows = []
        if os.environ.get("BLOOD_THING_AGENTS") == "1":
            rows = desktop_channels(
                project_label=lambda ident: record(project_file(ident)).get("label")
            )
        if action == "list":
            terminals = channels(base=base, enabled=enabled)
            if not rows or terminals[0]["id"] != "empty":
                rows.extend(terminals)
        print(json.dumps(rows[:64], ensure_ascii=False, separators=(",", ":")))
    elif action == "focus":
        return 0 if focus(arg, enabled=enabled) else 1
    elif action == "meter" and arg in LABELS:
        data = meter(arg, json.loads(sys.stdin.buffer.read(1024 * 1024)))
        if not data:
            return 1
        if arg == "claude":
            print(
                " · ".join(
                    f"{data[key]}{suffix}"
                    for key, suffix in (("context", "% context"), ("tokens", " tokens"))
                    if data[key] is not None
                )
            )
    else:
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, RecursionError):
        # Avoid printing local paths or malformed event contents to host logs.
        sys.exit(1)
