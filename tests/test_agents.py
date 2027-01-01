"""Offline telemetry and terminal tests. No live sessions or desktop automation."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "apps" / "agents"
sys.path.insert(0, str(APP))
import agent
import relay
import telemetry


class Sandbox(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")
        path.chmod(0o600)
        return path


class Desktop(Sandbox):
    now = 1000000000

    def sessions(self, **kwargs):
        args = {
            "home": self.root,
            "now": self.now,
            "branch": lambda _: "",
            "alive": lambda pid, start: pid == 22,
        }
        return telemetry.desktop_channels(**{**args, **kwargs})

    def codex(self):
        base = self.root / ".codex"
        (base / "sessions").mkdir(parents=True)
        log = base / "sessions" / "private.jsonl"
        self.db = sqlite3.connect(base / "state_5.sqlite")
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE threads (id,name,cwd,rollout_path,updated_at,tokens_used,git_branch,archived,source,title)"
        )
        self.db.executemany(
            "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?,?)",
            [
                (ident, "GPU", "/repo", str(log), t, 10, "main", archived, source, "secret")
                for ident, t, archived, source in [
                    ("private", self.now // 1000, 0, "vscode"),
                    ("archived", self.now // 1000, 1, "cli"),
                    ("ignored", self.now // 1000, 0, "untracked"),
                    ("old", 0, 0, "app-server"),
                ]
            ],
        )
        self.db.commit()
        info = {
            "model_context_window": 200000,
            "last_token_usage": {"total_tokens": 50000},
            "total_token_usage": {"total_tokens": 1500000},
        }
        log.write_text(
            "\n".join(
                json.dumps(line)
                for line in [
                    {
                        "type": "event_msg",
                        "payload": {
                            "type": "task_started",
                            "text": "secret",
                            "action": "private action",
                        },
                    },
                    {
                        "type": "response_item",
                        "payload": {
                            "type": "function_call",
                            "name": "exec_command",
                            "arguments": "private",
                        },
                    },
                    {"type": "event_msg", "payload": {"type": "token_count", "info": info}},
                ]
            )
        )
        return log

    def test_codex_reads_wal_and_reports_only_public_metadata(self):
        log = self.codex()
        (row,) = self.sessions()
        self.assertEqual(row["metrics"], ["25% context", "1.5M tokens", "50K / 200K"])
        self.assertEqual(row["subtitle"], "Last branch · main")
        self.assertEqual(row["status"], "Working   ·   Running a command   ·   repo")
        self.assertEqual(row["title"], "GPU")
        self.assertFalse(row["command"])
        self.assertEqual(row["description"], "1,500,000 tokens total")
        self.assertNotRegex(json.dumps(row), "private|secret|/repo|exec_command")
        self.assertTrue(self.sessions(now=self.now + 600000)[0]["status"].startswith("Working"))
        pinned = {"project_label": lambda ident: "Dash" if ident == row["id"] else ""}
        (project,) = self.sessions(
            **pinned, branch=lambda cwd: "feature" if cwd == str(telemetry.ROOT) else ""
        )
        self.assertTrue(project["status"].endswith("Dash"))
        self.assertEqual(project["subtitle"], "Branch · feature")
        self.assertEqual(self.sessions(**pinned)[0]["subtitle"], "No Git branch")
        for event, expected in [("task_complete", "Complete"), ("turn_aborted", "Stopped")]:
            with log.open("a") as f:
                f.write("\n" + json.dumps({"type": "event_msg", "payload": {"type": event}}))
            status = self.sessions()[0]["status"]
            self.assertTrue(status.startswith(expected))
            self.assertNotIn("Running a command", status)

    def test_codex_does_not_expose_arbitrary_activity_or_external_files(self):
        log = self.codex()
        self.write(
            log, {"type": "event_msg", "payload": {"type": "task_started", "action": "secret"}}
        )
        self.assertNotIn("secret", json.dumps(self.sessions()))
        outside = self.write(
            self.root / "external.jsonl",
            {"type": "event_msg", "payload": {"type": "task_complete"}},
        )
        log.unlink()
        log.symlink_to(outside)
        self.assertTrue(self.sessions()[0]["status"].startswith("Active"))
        self.assertTrue(self.sessions(now=self.now + 600000)[0]["status"].startswith("Recent"))
        self.db.execute(
            "UPDATE threads SET rollout_path=?, name='https://example.com', git_branch='Bearer secret'",
            (str(outside),),
        )
        self.db.commit()
        (row,) = self.sessions()
        self.assertEqual(row["title"], "repo")
        self.assertEqual(row["subtitle"], "No Git branch")
        self.assertEqual(row["metrics"], ["— ctx", "10 tokens", "— output"])

    def test_claude_tracks_cache_and_ignores_stale_snapshot_or_process(self):
        ident = "a" * 36
        base = self.root / ".claude"
        self.write(
            base / "sessions" / "22.json",
            {
                "pid": 22,
                "sessionId": ident,
                "cwd": "/repo",
                "status": "busy",
                "name": "Render optimization",
                "prompt": "secret",
            },
        )
        usage = {
            "input_tokens": 500,
            "cache_creation_input_tokens": 300,
            "cache_read_input_tokens": 200,
            "output_tokens": 75,
        }
        message = {
            "usage": usage,
            "content": [{"type": "tool_use", "name": "Edit", "input": "secret"}],
        }
        response = {"type": "assistant", "message": message, "gitBranch": "prior"}
        cost = {
            "type": "cost-state",
            "modelUsage": {"model": {"inputTokens": 2000, "outputTokens": 500}},
        }
        log = self.write(base / "projects" / "-repo" / (ident + ".jsonl"), cost)
        with log.open("a") as f:
            f.write("\n" + json.dumps(response) + '\n{"type":')
        (item,) = self.sessions(branch=lambda _: "main")
        self.assertEqual(item["subtitle"], "Branch · main")
        self.assertEqual(item["title"], "Render optimization")
        self.assertEqual(item["metrics"], ["1K ctx", "1.075K last turn", "75 output"])
        self.assertIn("Editing files", item["status"])
        self.assertNotIn("secret", json.dumps(item))
        self.assertEqual(self.sessions(alive=lambda *_: False), [])
        with log.open("a") as f:
            f.write("\n" + json.dumps(cost))
        (item,) = self.sessions()
        self.assertEqual(item["metrics"][1], "2.5K tokens")
        self.assertEqual(item["subtitle"], "Last branch · prior")

    def test_event_reads_are_bounded_and_skip_partial_records(self):
        log = self.root / "event.jsonl"
        log.write_text(
            '{"type":"assistant","payload":"' + "z" * (512 * 1024) + '"}\n{"type":"cost-state"}\n{'
        )
        events = list(telemetry.events(self.root, log, telemetry.CLAUDE_EVENT))
        self.assertEqual(events, [{"type": "cost-state"}])
        self.assertEqual(telemetry.tail(log, 4096, whole=True), "")

    def test_compact_rounds_to_four_significant_digits(self):
        cases = [
            (None, "—"),
            (0, "0"),
            (999, "999"),
            (1000, "1K"),
            (12345, "12.35K"),
            (123456, "123.5K"),
            (999999, "1M"),
            (1234000000, "1.234B"),
        ]
        for value, expected in cases:
            self.assertEqual(telemetry.compact(value), expected)

    def test_isolated_cli_works_without_node_and_respects_opt_in(self):
        # Run a copied adapter, isolated from the checkout's real .local records.
        app = self.root / "apps" / "agents"
        app.mkdir(parents=True)
        for name in ("relay.py", "telemetry.py"):
            shutil.copyfile(APP / name, app / name)
        self.codex()
        self.db.execute(
            "UPDATE threads SET updated_at=strftime('%s','now')+0, cwd='' WHERE id='private'"
        )
        self.db.commit()
        env = {"HOME": str(self.root), "PATH": "", "SYSTEMROOT": os.environ.get("SYSTEMROOT", "")}

        def read(action):
            result = subprocess.check_output(
                [sys.executable, "-I", "-B", str(app / "relay.py"), action], cwd=self.root, env=env
            )
            return json.loads(result)

        self.assertEqual(read("agents"), [])
        self.assertEqual(read("list")[0]["id"], "empty")
        env["BLOOD_THING_AGENTS"] = "1"
        rows = read("agents")
        self.assertEqual(rows, read("list"))
        self.assertEqual(rows[0]["label"], "Codex")
        self.assertEqual(rows[0]["metrics"][0], "25% context")
        self.assertNotRegex(json.dumps(rows), "private|secret")


class Terminal(Sandbox):
    def setUp(self):
        super().setUp()
        self.now = 550000
        self.panes = "A-1\t100\t/dev/ttys010\t/repo/mine\nB-2\t200\t/dev/ttys020\t/repo/mine\n"
        self.ps = "100 1 ttys010 /bin/zsh\n 110 100 ttys010 /usr/bin/claude\n 125 110 ttys010 python\n200 1 ttys020 codex"
        self.calls = []
        self.detached = False

    def execute(self, cmd, args, timeout=None):
        self.calls.append([cmd, *args])
        if cmd == "/usr/bin/osascript":
            if args[1] == relay.LIST:
                return self.panes
            if args[1] == relay.GHOSTTY:
                return "" if f"{args[2]}\t{args[3]}\t" in self.panes else None
            if args[1] == relay.TERMINAL:
                return ""
        if cmd == "/bin/ps":
            return "ttys010" if args[0] == "-p" else self.ps
        if cmd == "/usr/bin/git":
            if self.detached:
                return "55abcde" if "rev-parse" in args else None
            return "feat/relay"
        self.fail("Unexpected executable")

    def channels(self, enabled=True):
        return relay.channels(base=self.root, execute=self.execute, enabled=enabled, now=self.now)

    def focus(self, ident, enabled=True):
        return relay.focus(ident, execute=self.execute, enabled=enabled)

    def test_terminal_metadata_and_focus_use_both_ghostty_id_and_pid(self):
        rows = self.channels()
        self.assertEqual([r["label"] for r in rows], ["Claude Code", "Codex"])
        self.assertEqual(rows[0]["title"], "mine")
        self.assertEqual(rows[0]["subtitle"], "Branch · feat/relay")
        self.assertEqual(sum(c[0] == "/usr/bin/git" for c in self.calls), 1)
        self.assertNotIn("/repo", json.dumps(rows))
        self.assertEqual(rows[0]["metrics"], ["ttys010"])
        self.assertTrue(self.focus(rows[0]["id"]))
        self.assertEqual(self.calls[-1][-2:], ["A-1", "100"])
        self.panes = self.panes.replace("A-1\t100", "A-1\t777")
        self.assertFalse(self.focus(rows[0]["id"]))
        self.assertFalse(self.focus("g:bad path:100"))
        self.assertFalse(self.focus("g:A-1:0100"))
        self.panes = None
        self.assertFalse(self.channels()[0]["command"])
        self.assertIn("unavailable", self.channels()[0]["title"])

    def test_opt_in_and_validation(self):
        self.assertFalse(self.focus("g:A-1:100", False))
        self.assertFalse(self.channels(False)[0]["command"])
        self.assertEqual(self.calls, [])
        self.panes = (
            "A-1\t100\t/dev/ttys010\t/repo/"
            + "🍎" * 140
            + "\n"
            + self.panes
            + "bad\t-1\t/device\t/\n"
        )
        rows = self.channels()
        self.assertEqual(len(rows), 2)
        self.assertLessEqual(len(rows[0]["title"].encode()), 240)
        self.assertTrue(rows[0]["title"].endswith("…"))

    def test_terminal_registration_ends_when_child_leaves_tty(self):
        entry = self.write(
            self.root / "sessions" / "99.json",
            {"tty": "/dev/ttys020", "pid": 200, "command": "codex", "project": "demo"},
        )
        (row,) = self.channels(False)
        self.assertEqual(row["label"], "Codex")
        self.assertTrue(self.focus(row["id"]))
        self.ps = ""
        self.assertFalse(self.channels(False)[0]["command"])
        self.assertFalse(self.focus(row["id"]))
        entry.chmod(0o644)
        self.assertEqual(relay.record(entry), {})

    def test_usage_is_only_published_counts(self):
        codex = {
            "last": {"totalTokens": 500},
            "total": {"totalTokens": 10000},
            "modelContextWindow": 2500,
        }
        self.assertEqual(
            relay.usage("codex", {"params": {"tokenUsage": codex}}),
            {"tokens": 10000, "context": 20},
        )
        tokens = {"input": 10, "output": 4, "reasoning": 3, "cache": {"read": 9, "write": 7}}
        opencode = {
            "type": "message.updated",
            "properties": {"info": {"role": "assistant", "tokens": tokens}},
        }
        self.assertEqual(relay.usage("opencode", opencode), {"tokens": 33, "context": None})
        tokens["total"] = 17
        self.assertEqual(relay.usage("opencode", opencode), {"tokens": 17, "context": None})
        self.assertEqual(
            relay.usage("claude", {"context_window": {"used_percentage": 0}}),
            {"tokens": None, "context": 0},
        )
        self.assertIsNone(relay.usage("opencode", {"properties": {"info": {"role": "user"}}}))
        self.assertIsNone(relay.usage("claude", {"context_window": {"used_percentage": 111}}))
        self.assertIsNone(relay.usage("codex", {"tokenUsage": {"total": {"totalTokens": -1}}}))
        self.assertIsNone(relay.usage("codex", {"tokenUsage": {"total": {"totalTokens": True}}}))

    def test_meter_checks_parent_and_never_saves_private_fields(self):
        opts = {"base": self.root, "execute": self.execute, "now": self.now, "pid": 125}
        event = {
            "context_window": {
                "used_percentage": 21.5,
                "total_input_tokens": 1234,
                "total_output_tokens": 5,
            },
            "session_id": "private",
            "prompt": "secret",
        }
        self.assertFalse(
            relay.meter("codex", {"tokenUsage": {"total": {"totalTokens": 8}}}, **opts)
        )
        self.assertTrue(relay.meter("claude", event, **opts))
        file = self.root / "relay" / "ttys010.json"
        self.assertEqual(file.stat().st_mode & 0o777, 0o600)
        self.assertEqual(
            json.loads(file.read_text()),
            {"pid": 110, "provider": "claude", "at": self.now, "tokens": 1239, "context": 22},
        )
        self.assertEqual(self.channels()[0]["metrics"], ["ttys010", "22% context", "1,239 tokens"])
        self.now += 300001
        self.assertEqual(self.channels()[0]["metrics"], ["ttys010"])
        self.now -= 300001
        self.ps = self.ps.replace("110 100", "117 100")
        self.assertEqual(self.channels()[0]["metrics"], ["ttys010"])

    def test_detached_checkout_and_ghostty_tab_class(self):
        self.detached = True
        self.assertEqual(self.channels()[0]["subtitle"], "Detached · 55abcde")
        self.assertNotIn("& tab &", relay.LIST)
        self.assertIn("ASCII character 9", relay.LIST)

    def test_project_label_private_and_clearable(self):
        with patch.dict(os.environ, CODEX_THREAD_ID="sample"):
            self.assertEqual(relay.main(["project", "Dash"], self.root), 0)
            (path,) = list((self.root / "projects").glob("*.json"))
            self.assertEqual(relay.record(path), {"label": "Dash"})
            self.assertNotIn("sample", path.name)
            self.assertEqual(relay.main(["project", "--clear"], self.root), 0)
            self.assertFalse(path.exists())

    def test_registration_never_persists_args_and_cleans_up_on_exit(self):
        with (
            patch.dict(os.environ, TERM_PROGRAM="Apple_Terminal", INIT_CWD="/repo/mine"),
            patch("agent.os.ttyname", return_value="/dev/ttys020"),
            patch("agent.signal.signal"),
            patch("agent.subprocess.Popen") as child,
        ):
            child.return_value.pid = 200

            def wait():
                (path,) = (self.root / "sessions").glob("*.json")
                self.assertEqual(
                    relay.record(path),
                    {"tty": "/dev/ttys020", "pid": 200, "command": "opencode", "project": "mine"},
                )
                return 9

            child.return_value.wait.side_effect = wait
            self.assertEqual(agent.main(["opencode", "secret"], self.root), 9)
            self.assertEqual(list((self.root / "sessions").glob("*.json")), [])


if __name__ == "__main__":
    unittest.main()
