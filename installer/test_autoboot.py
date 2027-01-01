"""Offline login registration and process ownership tests."""

import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import autoboot as a
else:
    import autoboot as a


class LoginTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.options = {
            "home": self.home,
            "python": "/Python Tools/python3",
            "entry": "/Apps/Test & Tools/installer/autoboot.py",
            "adb": "/Platform Tools/adb",
            "platform": "darwin",
        }

    def test_platform_paths_and_quoting(self):
        mac = a.job("fake123", **self.options)
        self.assertNotIn("fake123", str(mac.path))
        self.assertIn(b"Test &amp; Tools", mac.data)
        self.assertEqual(
            plistlib.loads(mac.data)["ProgramArguments"],
            [
                "/Python Tools/python3",
                "-I",
                "-B",
                self.options["entry"],
                "watch",
                "fake123",
                "/Platform Tools/adb",
            ],
        )
        if sys.platform == "darwin":
            temp = self.home / "test.plist"
            temp.write_bytes(mac.data)
            subprocess.run(
                ["/usr/bin/plutil", "-lint", temp], check=True, capture_output=True
            )
        linux = a.job(
            "fake123", **{**self.options, "platform": "linux", "adb": "/a%b/$c"}
        )
        self.assertIn(b'ExecStart="/Python Tools/python3"', linux.data)
        self.assertIn(b"/a%%b/$$c", linux.data)
        win = a.job(
            "fake123", **{**self.options, "platform": "win32", "app_data": self.home}
        )
        self.assertEqual(win.path.suffix, ".cmd")
        self.assertIn(b'"/Apps/Test & Tools/installer/autoboot.py"', win.data)
        for serial in ("", "-a", "host:5555", "abc\nmore", "t; shutdown"):
            with self.assertRaises(ValueError):
                a.job(serial, **self.options)
        with self.assertRaises(ValueError):
            a.job("test", **{**self.options, "entry": "test\nbad"})

    def test_enable_and_disable_idempotent(self):
        events = []

        def change(enable, spec):
            self.assertTrue(spec.path.exists())
            events.append(enable)

        for action, expected in (
            ("status", False),
            ("enable", True),
            ("enable", True),
            ("status", True),
            ("disable", False),
            ("disable", False),
            ("status", False),
        ):
            self.assertEqual(
                a.configure(action, "test", change=change, **self.options), expected
            )
        self.assertEqual(events, [True, False])

    def test_error_rollback_and_unrelated_files(self):
        def change(*_):
            raise RuntimeError("no GUI")

        spec = a.job("test", **self.options)
        with self.assertRaisesRegex(RuntimeError, "no GUI"):
            a.configure("enable", "test", change=change, **self.options)
        self.assertFalse(spec.path.exists())
        spec.path.write_bytes(b"foreign")
        for action in ("enable", "disable"):
            with self.assertRaisesRegex(RuntimeError, "unrelated"):
                a.configure(action, "test", change=change, **self.options)
        self.assertEqual(spec.path.read_bytes(), b"foreign")

    def test_previous_registration_can_be_disabled_without_old_runtime(self):
        spec = a.job("test", **self.options)
        spec.path.parent.mkdir(parents=True)
        spec.path.write_bytes(
            plistlib.dumps({"Label": spec.label, "ProgramArguments": ["old"]})
        )
        with self.assertRaisesRegex(RuntimeError, "previous"):
            a.configure("enable", "test", change=lambda *_: self.fail(), **self.options)
        a.configure("disable", "test", change=lambda *_: None, **self.options)
        self.assertFalse(spec.path.exists())

    def test_windows_previous_watcher_path_stays_removed_after_enable(self):
        options = {**self.options, "platform": "win32", "app_data": self.home}
        spec = a.job("test", **options)
        legacy = spec.path.with_name(spec.label + ".cmd")
        legacy.parent.mkdir(parents=True)
        legacy.write_bytes(f"@echo off\r\nrem {spec.label}\r\n".encode())
        with self.assertRaisesRegex(RuntimeError, "previous"):
            a.configure("enable", "test", change=lambda *_: self.fail(), **options)
        a.configure("disable", "test", change=lambda *_: None, **options)
        a.configure("enable", "test", change=lambda *_: None, **options)
        self.assertFalse(legacy.exists())
        self.assertEqual(spec.path.read_bytes(), spec.data)

    def test_reconnect_requires_physical_removal(self):
        s = a.Reconnect()
        self.assertFalse(s.step("waiting"))
        self.assertTrue(s.step("ready"))
        self.assertFalse(s.step("ready"))
        s.closed(0)
        self.assertFalse(s.step("waiting"))
        self.assertFalse(s.step("ready"))
        s.step("absent")
        s.step("busy")
        self.assertFalse(s.step("ready"))
        s.step("absent")
        for _ in range(3):
            self.assertTrue(s.step("ready"))
            s.closed(1)
        self.assertFalse(s.step("ready"))
        s.step("absent")
        self.assertTrue(s.step("ready"))
        s.closed(75)
        self.assertFalse(s.step("ready"))

    def test_probe_only_rearms_on_absence(self):
        with patch.object(a.subprocess, "run") as run:
            run.side_effect = subprocess.TimeoutExpired("adb", 4)
            self.assertEqual(a.probe("adb", "one"), "waiting")
            run.side_effect = None
            run.return_value = subprocess.CompletedProcess(
                [], 1, "", "device 'one' not found"
            )
            self.assertEqual(a.probe("adb", "one"), "absent")

    def test_login_uses_isolated_worker_and_forwards_stop(self):
        spec = a.job("test", **self.options)
        spec.path.parent.mkdir(parents=True)
        spec.path.write_bytes(spec.data)
        with (
            patch.object(a, "job", return_value=spec),
            patch.object(a.signal, "signal"),
            patch.object(a.wireless, "marked", return_value=True),
            patch.object(a.subprocess, "Popen") as spawn,
            patch.object(a.threading, "Event") as event,
        ):
            event.return_value.is_set.side_effect = [False, True]
            spawn.return_value.poll.return_value = None
            a.watch("test", "/tools/adb")
            self.assertEqual(
                spawn.call_args.args[0],
                [sys.executable, "-I", "-B", "scripts/native.py", "test"],
            )
            self.assertEqual(spawn.call_args.kwargs["env"]["BLOOD_THING_AUTO"], "1")
            spawn.return_value.terminate.assert_called_once()
