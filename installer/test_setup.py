"""Wizard tests use no ADB, USB, login registration, or network."""

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import runtime
    from . import setup as s
else:
    import runtime
    import setup as s


class Wizard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.stack = self.enterContext(contextlib.ExitStack())
        self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.stack.enter_context(
            patch.multiple(
                s,
                LOCAL=self.home,
                PAIRED=self.home / "paired",
                BACKUPS=self.home / "backups",
            )
        )
        self.stack.enter_context(
            patch.multiple(
                s.wireless,
                MARKER=self.home / "marker",
                RADIO=self.home / "radio",
                LOCAL=self.home,
            )
        )
        self.device = self.stack.enter_context(
            patch.object(
                s.standalone,
                "status",
                return_value={"installed": False, "running": False},
            )
        )
        self.run_step = self.stack.enter_context(patch.object(s, "run"))
        self.yes = self.stack.enter_context(patch.object(s, "yes", return_value=True))
        self.stack.enter_context(
            patch.object(
                s.shutil,
                "disk_usage",
                return_value=type("Disk", (), {"free": 50 * 1024**3}),
            )
        )
        self.stack.enter_context(patch.object(s.shutil, "which", return_value="git"))

    def test_dash_is_default_and_legacy_slashes_still_work(self):
        s.PAIRED.write_text("ONE")
        with (
            patch.object(s.standalone, "status", return_value={"installed": True}),
            patch.object(s.desktop, "configure") as configure,
            patch.object(s, "ask", side_effect=["", "cancel", "cancel"]),
        ):
            s.desktop_setup("adb", "ONE", "enable")
            configure.assert_called_once_with(
                "adb", "ONE", "enable", "dash", check=True
            )
            configure.reset_mock()
            s.desktop_setup("adb", "ONE", "enable", "shift")
            configure.assert_called_once_with(
                "adb", "ONE", "enable", "eyes", check=True
            )

    def test_boot_marker_requires_confirmation_and_current_service(self):
        s.PAIRED.write_text("ONE")
        expected = s.standalone.sha(s.standalone.script(s.standalone.SERVICE))
        with (
            patch.object(s.standalone, "status", return_value={"running": True}),
            patch.object(s.standalone, "adb_command") as adb,
            patch.object(s.boot_record, "configure") as confirm,
        ):
            adb.return_value = "old-launcher"
            with self.assertRaises(RuntimeError):
                s.boot_setup("adb", "ONE", "confirm")
            confirm.assert_not_called()
            adb.reset_mock()
            adb.return_value = expected
            confirm.return_value = False
            s.boot_setup("adb", "ONE", "confirm")
            adb.assert_called_once()
            confirm.return_value = True
            adb.side_effect = [expected, "ENABLED"]
            s.boot_setup("adb", "ONE", "confirm")
            self.assertIn("printf shift-v1", adb.call_args.args[-1])

    def test_detect_usb_only(self):
        self.run_step.side_effect = [
            "phone:5555 device model:Car_Thing\nONE device usb:123 model:Car_Thing",
            "SHORT_VERSION v8.9.2-release\n0\nscreen-ready",
        ]
        self.assertEqual(s.find("adb"), "ONE")

    def test_wrong_ambiguous_offline(self):
        line = "ONE device usb:123 model:Car_Thing"
        for result in [
            line + "\nTWO device usb:456 model:Car_Thing",
            "ONE unauthorized usb:123",
            line,
        ]:
            self.run_step.side_effect = [result, "wrong product"]
            with self.assertRaises(RuntimeError):
                s.find("adb")

    def test_existing_firmware_no_flash_or_network(self):
        self.yes.side_effect = [True, False, True]
        with (
            patch.object(s.sys, "argv", ["install"]),
            patch.object(s, "runtime", return_value="adb"),
            patch.object(s, "find", return_value="ONE"),
            patch.object(s, "maintenance") as fw,
        ):
            s.main()
        fw.assert_not_called()
        self.assertEqual(s.paired(), "ONE")
        self.assertEqual(
            self.run_step.call_args_list[0].args,
            (s.sys.executable, "-I", "-B", "scripts/native.py", "--check", "ONE"),
        )
        self.assertEqual(
            self.run_step.call_args_list[1].args,
            (s.sys.executable, "-I", "-B", "installer/autoboot.py", "enable", "ONE"),
        )

    def test_new_host_attaches_without_replacing_running_display(self):
        self.device.return_value = {
            "installed": True,
            "running": True,
            "current": "a" * 64,
        }
        self.yes.side_effect = [True, False]
        with (
            patch.object(s.standalone, "adb_command", return_value="READY") as probe,
            patch.object(s, "persistent") as install,
        ):
            s.connect("adb", "ONE", True)
        install.assert_not_called()
        self.assertIn("sha256sum -cs SHA256SUMS", probe.call_args.args[-1])
        self.assertEqual(s.paired(), "ONE")
        self.assertTrue(s.wireless.marked("ONE"))
        self.assertFalse(s.wireless.RADIO.exists())
        self.run_step.assert_called_once()
        self.assertEqual(
            self.run_step.call_args.args,
            (s.sys.executable, "-I", "-B", "scripts/native.py", "ONE"),
        )

    def test_unverified_display_does_not_pair_or_take_over_gpu(self):
        self.device.return_value = {
            "installed": True,
            "running": True,
            "current": "a" * 64,
        }
        with (
            patch.object(s.standalone, "adb_command", return_value=""),
            self.assertRaises(RuntimeError),
        ):
            s.connect("adb", "ONE", False)
        self.assertIsNone(s.paired())
        self.assertFalse(s.wireless.marked("ONE"))
        self.run_step.assert_not_called()

    def test_trust_precedes_standalone_probe(self):
        self.yes.return_value = False
        s.connect("adb", "ONE", False)
        self.device.assert_not_called()
        self.assertIsNone(s.paired())

    def test_bad_gpu_does_not_pair(self):
        self.run_step.side_effect = RuntimeError("GPU")
        with self.assertRaises(RuntimeError):
            s.connect("adb", "ONE", True)
        self.assertIsNone(s.paired())

    def test_backup_precedes_flash(self):
        with patch.object(s, "prepare"), patch.object(s, "firmware") as fw:
            s.maintenance("setup")
            self.assertEqual(
                [a.args[0] for a in fw.call_args_list], ["backup", "verify", "flash"]
            )
            self.assertEqual(len({a.args[1] for a in fw.call_args_list}), 1)
            self.assertEqual(fw.call_args.args[2], s.ARCHIVE)

    def test_bad_verify_cannot_flash(self):
        with (
            patch.object(s, "prepare"),
            patch.object(
                s, "firmware", side_effect=[None, RuntimeError("bad image")]
            ) as fw,
        ):
            with self.assertRaises(RuntimeError):
                s.maintenance("setup")
            self.assertEqual(
                [a.args[0] for a in fw.call_args_list], ["backup", "verify"]
            )

    def test_recovery_verifies_before_usb_and_skips_zip(self):
        with (
            patch.object(s, "prepare"),
            patch.object(s, "firmware") as fw,
            patch.object(s, "provision") as provision,
        ):
            s.maintenance("restore", self.home)
            self.assertEqual(fw.call_args_list[0].args, ("verify", self.home))
            self.assertEqual(fw.call_args.args, ("restore", self.home, None))
            self.assertNotIn(("download",), [c.args for c in provision.call_args_list])

    def test_unknown_usb_or_cancel_stops(self):
        with (
            patch.object(s, "ask"),
            patch.object(s, "provision", return_value="ambiguous") as p,
        ):
            with self.assertRaises(RuntimeError):
                s.prepare()
            p.assert_called_once_with("detect")
            self.yes.return_value = False
            p.return_value = "bootrom"
            with self.assertRaises(RuntimeError):
                s.prepare()
            self.assertEqual(p.call_count, 2)

    def test_never_reuse_existing_backup_folder(self):
        with self.assertRaises(RuntimeError):
            s.maintenance("backup", self.home)
        self.run_step.assert_not_called()

    def test_bootrom_prepare_checked_again(self):
        with (
            patch.object(s, "ask"),
            patch.object(s, "provision", side_effect=["bootrom", None, "burn"]) as p,
        ):
            s.prepare()
            self.assertEqual(
                [a.args[0] for a in p.call_args_list], ["detect", "prepare", "detect"]
            )

    def test_portable_runtime_only_requires_python_and_adb(self):
        with (
            patch.object(s, "available", return_value="/tools/adb") as tool,
            patch.object(s, "install_tool") as download,
        ):
            self.assertEqual(s.runtime(), "/tools/adb")
            tool.assert_called_once_with()
            download.assert_not_called()
            self.run_step.assert_not_called()

    def test_changed_apps_fail_before_downloading_tools(self):
        root = self.home / "bundle"
        s.shutil.copytree(s.standalone.BUNDLE, root)
        (root / "apps.json").write_text("[]")
        with (
            patch.object(s.standalone, "BUNDLE", root),
            patch.object(s, "available") as tool,
            self.assertRaisesRegex(RuntimeError, "checksum mismatch"),
        ):
            s.runtime()
        tool.assert_not_called()

    def test_removal_needs_no_bridge_or_adb(self):
        s.PAIRED.write_text("ONE")
        with (
            patch.object(s.sys, "argv", ["install", "autoboot", "disable"]),
            patch.object(s, "available") as tool,
        ):
            s.main()
        tool.assert_not_called()
        self.assertEqual(
            self.run_step.call_args.args,
            (s.sys.executable, "-I", "-B", "installer/autoboot.py", "disable", "ONE"),
        )

    def test_no_key_rotation_without_psk(self):
        s.PAIRED.write_text("ONE")
        with (
            patch.object(s, "supports_bluetooth", return_value=False),
            patch.object(
                s.standalone,
                "status",
                return_value={"installed": True, "running": False},
            ),
            patch.object(s.wireless, "provision") as provision,
            self.assertRaisesRegex(RuntimeError, "PSK"),
        ):
            s.persistent("adb", "ONE", "bluetooth", "enable")
        provision.assert_not_called()

    def test_refuse_wrong_runtime_hash(self):
        reply = io.BytesIO(b"changed")
        reply.geturl = lambda: "https://example.invalid"
        with (
            patch.object(runtime.urllib.request, "urlopen", return_value=reply),
            self.assertRaises(RuntimeError),
        ):
            runtime.download(reply.geturl(), self.home / "local", "0" * 64)


if __name__ == "__main__":
    unittest.main()
