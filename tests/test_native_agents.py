"""Offline checks for the standalone macOS provider. No hardware or real accounts."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "apps/agents/provider.swift"


@unittest.skipUnless(sys.platform == "darwin", "macOS provider")
class NativeAgents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.provider = Path(temp.name) / "dash-agents"
        subprocess.run(
            ["xcrun", "swiftc", str(SOURCE), "-o", str(cls.provider)], check=True
        )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = {
            "HOME": str(self.home),
            "DASH_HOME": str(self.home / "Dash Data"),
            "BLOOD_THING_AGENTS": "1",
            "PATH": "/nonexistent",
        }
        self.project = self.home / "demo"
        self.now = int(time.time() * 1000)

    def invoke(self, *args, ok=True):
        result = subprocess.run(
            [self.provider, *args],
            cwd=self.home,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=3,
        )
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        self.assertNotRegex(
            result.stdout + result.stderr,
            r"private|secret|arguments|exec_command|/demo",
        )
        return result.stdout

    def create_database(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL")
        return db

    def test_codex_counters_and_opt_in(self):
        root = self.home / ".codex"
        db = self.create_database(root / "state_5.sqlite")
        path = root / "sessions/private.jsonl"
        path.parent.mkdir()
        events = [
            {"type": "event_msg", "payload": {"type": "task_started"}},
            {
                "type": "response_item",
                "payload": {
                    "type": "function_call",
                    "name": "exec_command",
                    "arguments": "secret",
                },
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {"total_tokens": 50000},
                        "total_token_usage": {"total_tokens": 1500000},
                        "model_context_window": 200000,
                    },
                },
            },
        ]
        path.write_text("\n".join(map(json.dumps, events)))
        db.execute(
            "CREATE TABLE threads(id,name,cwd,rollout_path,updated_at,tokens_used,git_branch,archived,source)"
        )
        db.executemany(
            "INSERT INTO threads VALUES(?,?,?,?,?,?,?,?,?)",
            [
                (
                    "private",
                    "GPU",
                    str(self.project),
                    str(path),
                    self.now // 1000,
                    10,
                    "main",
                    0,
                    "cli",
                ),
                (
                    "other",
                    "secret",
                    "/demo",
                    str(path),
                    self.now // 1000,
                    10,
                    "main",
                    1,
                    "cli",
                ),
            ],
        )
        db.commit()
        (agent,) = json.loads(self.invoke("list"))
        self.assertEqual(
            agent["id"], "agent:" + hashlib.sha256(b"Codexprivate").hexdigest()[:24]
        )
        self.assertEqual(agent["metrics"], ["25% context", "1.5M tokens", "50K / 200K"])
        self.assertEqual(agent["subtitle"], "Last branch · main")
        self.assertEqual(agent["status"], "Working   ·   Running a command   ·   demo")
        self.assertEqual(agent["description"], "1,500,000 tokens total")
        outside = self.home / "outside.jsonl"
        path.rename(outside)
        path.symlink_to(outside)
        db.execute(
            "UPDATE threads SET name='https://secret',git_branch='Bearer secret'"
        )
        db.commit()
        (agent,) = json.loads(self.invoke("agents"))
        self.assertEqual(agent["title"], "demo")
        self.assertEqual(agent["metrics"], ["— ctx", "10 tokens", "— output"])
        self.assertEqual(agent["subtitle"], "No Git branch")
        del self.env["BLOOD_THING_AGENTS"]
        self.assertEqual(json.loads(self.invoke("agents")), [])

    def test_claude_reads_bounded_log_and_worktree_branch(self):
        root = self.home / ".claude"
        sid = "b" * 36
        (root / "sessions").mkdir(parents=True)
        (root / "sessions/1.json").write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "sessionId": sid,
                    "cwd": "/demo",
                    "updatedAt": self.now,
                    "status": "busy",
                    "name": "Render",
                    "prompt": "secret",
                }
            )
        )
        log = root / "projects/-demo" / (sid + ".jsonl")
        log.parent.mkdir(parents=True)
        message = {
            "usage": {
                "input_tokens": 500,
                "cache_creation_input_tokens": 300,
                "cache_read_input_tokens": 200,
                "output_tokens": 75,
            },
            "content": [{"type": "tool_use", "name": "Edit", "input": "secret"}],
        }
        cost = {
            "type": "cost-state",
            "modelUsage": {"m": {"inputTokens": 2000, "outputTokens": 500}},
        }
        log.write_text(
            "X" * 524288
            + "\n"
            + json.dumps({"type": "assistant", "message": message})
            + "\n"
            + json.dumps(cost)
            + '\n{"type":'
        )
        (agent,) = json.loads(self.invoke("agents"))
        self.assertIn("Editing files", agent["status"])
        self.assertEqual(agent["metrics"], ["1K ctx", "2.5K tokens", "75 output"])
        (self.project / ".git").mkdir(parents=True)
        (self.project / ".git/HEAD").write_text("ref: refs/heads/feature/test\n")
        db = self.create_database(self.home / ".local/share/opencode/opencode.db")
        db.execute(
            "CREATE TABLE session(id,directory,time_updated,time_archived,parent_id,title)"
        )
        db.execute("CREATE TABLE message(id,session_id,time_created,data)")
        db.execute(
            "INSERT INTO session VALUES(?,?,?,NULL,NULL,'secret')",
            ("private", str(self.project), self.now + 1),
        )
        db.execute(
            "INSERT INTO message VALUES('id','private',?,?)",
            (
                self.now,
                json.dumps(
                    {
                        "role": "assistant",
                        "tokens": {
                            "input": 50,
                            "output": 10,
                            "cache": {"read": 20},
                            "total": 80,
                        },
                        "other": "secret",
                    }
                ),
            ),
        )
        db.commit()
        opencode, claude = json.loads(self.invoke("list"))
        self.assertEqual(opencode["label"], "OpenCode")
        self.assertEqual(opencode["metrics"], ["70 ctx", "80 last turn", "10 output"])
        self.assertEqual(opencode["subtitle"], "Branch · feature/test")
        self.assertEqual(claude["label"], "Claude Code")

    def test_versioned_codex_without_optional_columns(self):
        base = self.home / "Alternate Codex"
        self.env["CODEX_HOME"] = str(base)
        for version in [9, 10]:
            db = self.create_database(base / f"state_{version}.sqlite")
            db.execute("CREATE TABLE threads(id,updated_at,archived,source,title)")
            db.execute(
                "INSERT INTO threads VALUES(?,?,0,'desktop','secret')",
                (f"thread-{version}", self.now // 1000),
            )
            db.commit()
        (agent,) = json.loads(self.invoke("agents"))
        self.assertEqual(
            agent["id"], "agent:" + hashlib.sha256(b"Codexthread-10").hexdigest()[:24]
        )
        self.assertEqual(agent["title"], "Codex")
        self.assertEqual(agent["subtitle"], "No Git branch")
        self.assertEqual(agent["description"], "Usage pending")

    def test_remote_sessions_are_read_only_bounded_and_never_reshared(self):
        path = Path(self.env["DASH_HOME"]) / "remote-agents.json"
        path.parent.mkdir(mode=0o700)
        item = {
            "id": "agent:" + "a" * 24,
            "command": False,
            "label": "Codex",
            "title": "Compiler",
            "status": "Working",
            "metrics": ["5% context", "1K tokens", "500 / 10K", "secret"],
            "action": "secret",
            "payload": "secret",
            "description": "1,000 tokens total",
        }

        def save(items, mode=0o600):
            path.write_text(json.dumps(items))
            path.chmod(mode)

        save(
            [
                item,
                {**item, "command": True},
                {**item, "id": "g:one:22"},
                {**item, "label": "Terminal"},
                {"id": item["id"], "label": "OpenCode"},
            ]
        )
        (remote,) = json.loads(self.invoke("agents"))
        self.assertFalse(remote["command"])
        self.assertNotEqual(remote["id"], item["id"])
        self.assertRegex(remote["id"], "^agent:[a-f0-9]{24}$")
        self.assertEqual(remote["status"], "Remote · Working")
        self.assertEqual(remote["title"], "Compiler")
        self.assertEqual(remote["metrics"], item["metrics"][:3])
        self.invoke("focus", remote["id"], ok=False)
        self.env["DASH_LOCAL_ONLY"] = "1"
        self.assertEqual(json.loads(self.invoke("agents")), [])
        del self.env["DASH_LOCAL_ONLY"]
        old = time.time() - 13
        os.utime(path, (old, old))
        self.assertEqual(json.loads(self.invoke("agents")), [])
        save([item], 0o644)
        self.assertEqual(json.loads(self.invoke("agents")), [])
        save([{**item, "padding": "X" * 65536}])
        self.assertEqual(json.loads(self.invoke("agents")), [])
        save([item])
        target = path.with_suffix(".bak")
        path.rename(target)
        path.symlink_to(target)
        self.assertEqual(json.loads(self.invoke("agents")), [])

    def test_reject_unknown_or_invalid_focus(self):
        for token in [
            "g:closed:123",
            "t:ttys001:1",
            "t:../../foo:1",
            "g:foo:00012",
            "g:x:2147483648",
        ]:
            self.invoke("focus", token, ok=False)


if __name__ == "__main__":
    unittest.main()
