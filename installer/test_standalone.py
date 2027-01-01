"""Standalone install tests. All ADB calls are mocked. Mounts are simulated."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import standalone as api
else:
    import standalone as api


class StandaloneTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(patch.object(api, "BUNDLE", self.root))
        self.commands = []
        self.active = "-"
        self.installed = False
        self.adb = self.enterContext(
            patch.object(api, "adb_command", side_effect=self.fake_adb)
        )
        self.package()

    def test_service_embeds_checked_boot_record_handler(self):
        service = api.script(api.SERVICE)
        self.assertNotIn(b"# EMBED_BOOT_RECORD", service)
        embedded = service.split(b" - healthy <<'SHIFT_CONFIRM'\n")[1].split(
            b"\nSHIFT_CONFIRM\n"
        )[0]
        self.assertEqual(embedded, api.script("boot_record.py").rstrip())
        compile(embedded, "<boot check>", "exec")

    def package(self):
        hashes = {}
        for name in api.FILES:
            data = (
                b"B\t1\ttest\n"
                if name == "catalog.tsv"
                else b"\x7fELF\x01\x01" + bytes(12) + b"\x28\x00" + name.encode()
            )
            (self.root / name).write_bytes(data)
            hashes[name] = api.sha(data)
        (self.root / "manifest.json").write_text(
            json.dumps(
                {"target": "thinglabs-8.9.2-armhf", "version": 1, "sha256": hashes}
            )
        )

    def fake_adb(self, adb, serial, mode, *args):
        self.commands.append((mode, *args))
        if mode == "push":
            self.payload = {
                Path(name).name: Path(name).read_bytes() for name in args[:-1]
            }
            return ""
        cmd = args[0]
        if cmd.startswith("set -- status "):
            return f"STATUS {int(self.installed)} 0 0 {self.active} -"
        if "mktemp -d /var/blood-stage-" in cmd:
            return "/var/blood-stage-123ABC"
        if "&& /bin/sh standalone-install.sh" in cmd:
            action, _, release = cmd.split()[-3:]
            self.assertIn(api.sha(self.payload[api.INSTALLER]), cmd)
            if action == "install":
                self.assertEqual(release, api.sha(self.payload[api.MANIFEST]))
                for name in (*api.FILES, api.SERVICE):
                    self.assertIn(
                        api.sha(self.payload[name]).encode() + b"  " + name.encode(),
                        self.payload[api.MANIFEST],
                    )
            self.active = release
            self.installed = action == "install"
            return "COMMITTED"
        self.assertIn("rmdir /var/blood-stage-", cmd)
        return ""

    def test_install_uninstall_no_live_session_control(self):
        self.assertTrue(api.install("adb", "test")["installed"])
        self.assertFalse(api.uninstall("adb", "test")["installed"])
        for _, *args in self.commands:
            for forbidden in (
                "reboot",
                "supervisorctl ",
                "killall ",
                "reverse ",
                "rm -rf",
            ):
                self.assertNotIn(forbidden, " ".join(args))
        self.assertNotIn("bridge.key", self.payload)

    def test_read_only_status(self):
        status = api.status("adb", "test")
        self.assertFalse(status["installed"])
        self.assertIsNone(status["current"])
        self.assertEqual(len(self.commands), 1)
        for mutating in (
            "mktemp",
            "mount -o",
            "rm -",
            "mv -",
            "mkdir",
            "chmod",
            "flock",
        ):
            self.assertNotIn(mutating, self.commands[0][1])

    def test_bad_bundle_issues_no_commands(self):
        (self.root / "blood-radio").write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            api.install("adb", "test")
        self.adb.assert_not_called()

    def test_live_service_or_unsafe_probe_fails_closed(self):
        for response in ("STATUS 1 1 0 - -", "STATUS 1 0 0 ../../etc -", ""):
            self.adb.side_effect = [response]
            with self.assertRaises(RuntimeError):
                api.uninstall("adb", "test")

    def test_unsafe_stage_rejected_before_push(self):
        self.adb.side_effect = ["STATUS 0 0 0 - -", "/var/blood-stage-123ABC;exit"]
        with self.assertRaises(RuntimeError):
            api.install("adb", "test")
        self.assertEqual(self.adb.call_count, 2)

    @unittest.skipIf(os.name == "nt", "POSIX launcher")
    def test_synthetic_back_stops_radio_and_missing_key_skips_it(self):
        # A short-lived fake UI simulates Back. Neither shim uses USB, radio
        # hardware or the real Wayland connection.
        release = self.root / "current"
        release.mkdir()
        (self.root / "wayland-0").touch()
        ui = release / "blood-thing"
        radio = release / "blood-radio"
        ui.write_text('#!/bin/sh\necho "$1" > arg\nsleep 0.15\n')
        radio.write_text(
            '#!/bin/sh\ntrap "echo stopped > state; exit 0" TERM\necho running > state\nwhile :; do sleep 0.02; done\n'
        )
        ui.chmod(0o700)
        radio.chmod(0o700)
        body = (
            api.script(api.SERVICE)
            .decode()
            .replace("/var/blood-thing", "$FIXTURE")
            .replace("/etc/supervisor.d/", "$FIXTURE/")
            .replace("/run/wayland", "$FIXTURE")
            .replace("/run/blood-thing-", "$FIXTURE/blood-thing-")
        )
        body = body.replace("! -S", "! -f").replace("sleep 5", ":")
        prelude = """
FIXTURE=$PWD
flock() { :; }
timeout() {
    case "$*" in
        *" status superbird") echo RUNNING ;;
        *" stop superbird") echo stop >> vendor ;;
        *" start superbird") echo start >> vendor ;;
        *" info") echo "current settings: powered $(cat page 2>/dev/null || :)" ;;
        *" connectable on") echo connectable > page ;;
        *" connectable off") echo restored > page ;;
    esac
}
sha256sum() { echo current; }
pidof() { [ "$1" = chrome ]; }
stat() { echo 0:600:32:1; }
"""
        for paired, native in ((False, False), (True, False), (True, True)):
            if native:
                (self.root / "blood-thing-native.conf").touch()
                (release / "vendor").unlink()
            if paired:
                (self.root / "bridge.key").write_bytes(bytes(32))
            subprocess.run(
                ["/bin/sh"],
                cwd=self.root,
                text=True,
                input=prelude + body,
                check=True,
                timeout=6,
                capture_output=True,
            )
            self.assertEqual((release / "arg").read_text().strip(), "--standalone")
            self.assertFalse((self.root / "blood-thing-service.pid").exists())
            self.assertEqual((release / "state").exists(), paired)
            if paired and not native:
                self.assertEqual(
                    (release / "vendor").read_text().split(), ["stop", "start"]
                )
            else:
                self.assertFalse((release / "vendor").exists())
            if paired:
                self.assertEqual((release / "state").read_text().strip(), "stopped")
                self.assertEqual((release / "page").read_text().strip(), "restored")

    @unittest.skipIf(os.name == "nt", "POSIX launcher")
    def test_backlight_auto_manual_handoff_and_range(self):
        (self.root / "max_brightness").write_text("255")
        body = (
            api.script(api.SERVICE)
            .decode()
            .replace("/sys/class/backlight/aml-bl", "$PWD")
            .replace("/run/blood-thing-manual", "$PWD/manual")
        )

        def change(value, success=True):
            mock = 'timeout() { echo "$3" >> service; }\n'
            result = subprocess.run(
                ["/bin/sh", "-s", "brightness", value],
                cwd=self.root,
                text=True,
                input=mock + body,
                check=False,
                capture_output=True,
                timeout=3,
            )
            self.assertEqual(result.returncode == 0, success)

        change("-1", False)
        change("11", False)
        self.assertFalse((self.root / "service").exists())
        levels = []
        for value in range(1, 11):
            change(str(value))
            levels.append(int((self.root / "brightness").read_text()))
        self.assertEqual(levels, [230, 204, 179, 153, 128, 102, 77, 51, 26, 12])
        self.assertTrue(all(0 < b < a < 255 for a, b in zip(levels, levels[1:])))
        change("0")
        change("0")
        self.assertFalse((self.root / "manual").exists())
        self.assertEqual((self.root / "service").read_text().split(), ["stop", "start"])

    @unittest.skipIf(os.name == "nt", "POSIX symlink swap")
    def test_swap_never_follows_old_directory_link(self):
        source = api.script(api.INSTALLER).decode()
        link = (
            "link_release() {"
            + source.split("link_release() {", 1)[1].split("\n}", 1)[0]
            + "\n}"
        )
        link = link.replace("/usr/bin/python3", '"$HOSTPYTHON"')
        (self.root / "releases/old").mkdir(parents=True)
        (self.root / "releases/new").mkdir()
        code = (
            "set -eu\nbase=$PWD\nHOSTPYTHON=$1\n"
            + link
            + "\nlink_release current old\nlink_release current new\n"
        )
        subprocess.run(
            ["/bin/sh", "-c", code, "sh", sys.executable], cwd=self.root, check=True
        )
        self.assertTrue((self.root / "current").samefile(self.root / "releases/new"))
        self.assertEqual(list((self.root / "releases/old").iterdir()), [])

    @unittest.skipIf(os.name == "nt", "POSIX launcher")
    def test_scripts_parse(self):
        for name in (api.INSTALLER, api.SERVICE):
            subprocess.run(["/bin/sh", "-n"], input=api.script(name), check=True)

    @unittest.skipIf(os.name == "nt", "POSIX launcher")
    def test_simulated_mount_cleanup_on_success_and_copy_failure(self):
        # Run just the isolated transaction with fake mounts and a private
        # directory. No USB calls, privileged operations, or system paths.
        transaction = (
            api.script(api.INSTALLER)
            .decode()
            .split("restore_mount() {", 1)[1]
            .split('case "$action" in', 1)[0]
        )
        transaction = "restore_mount() {" + transaction.replace(
            "/etc/supervisor.d/", "./"
        ).replace("mount -o remount,", "simulated ").replace("/dev/root /", "")
        self.assertNotIn("mount -o", transaction)
        self.assertNotIn("/etc/", transaction)
        self.assertNotIn("/dev/root", transaction)
        helpers = """
set -eu
conf=app.conf
conf_sha=correct
fail() { exit 1; }
absent() { [ ! -e "$1" ]; }
sha() { echo correct; }
ro() { [ "$(cat state)" = ro ]; }
simulated() { echo "$1" >state; }
sync() { :; }
"""
        for success in (False, True):
            (self.root / "state").write_text("ro\n")
            if success:
                (self.root / "standalone.conf").write_bytes(api.script(api.CONF))
            code = helpers + transaction + "\nsystem_change add\n"
            run = subprocess.run(
                ["/bin/sh"],
                cwd=self.root,
                input=code,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual((self.root / "state").read_text().strip(), "ro")
            self.assertEqual(run.returncode == 0, success, run.stderr)
            self.assertEqual((self.root / "app.conf").exists(), success)


if __name__ == "__main__":
    unittest.main()
