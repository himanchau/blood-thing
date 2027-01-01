"""Only synthetic records, mocked processes and temporary ordinary files."""

import os
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock, patch

if __package__:
    from . import boot_record as boot
    from . import standalone
else:
    import boot_record as boot
    import standalone


FIRST = bytes.fromhex(
    "00414230010000000f0600000e070100000000000000000000000000331c8491"
)
SUCCESS = bytes.fromhex(
    "00414230010000000f0701000e0701000000000000000000000000000bacb228"
)
ARGS = "root=/dev/mmcblk0p14 androidboot.slot_suffix=_a"


def image(record=FIRST):
    return bytes(2048) + record + bytes(8388608 - 2080)


def modified(index, value):
    body = bytearray(FIRST[:28])
    body[index] = value
    return image(bytes(body) + zlib.crc32(body).to_bytes(4, "big"))


class BootRecord(unittest.TestCase):
    def test_only_confirmation_and_crc_change(self):
        expected = image(SUCCESS)
        self.assertEqual(boot.confirmed(image()), expected)
        self.assertEqual(boot.confirmed(expected), expected)
        for tries in range(1, 7):
            self.assertEqual(boot.confirmed(modified(9, tries)), expected)

    @unittest.skipUnless(os.name == "posix", "Linux device I/O")
    def test_healthy_recovers_from_prior_interrupted_boot_and_is_idempotent(self):
        import fcntl
        import signal
        import stat
        from unittest.mock import mock_open

        dev = Mock(st_mode=stat.S_IFBLK, st_rdev=os.makedev(179, 16))
        before, after = modified(9, 5), image(SUCCESS)
        with (
            patch("builtins.open", mock_open()),
            patch.object(fcntl, "flock"),
            patch.object(os, "open", return_value=999),
            patch.object(os, "close"),
            patch.object(os, "fstat", return_value=dev),
            patch.object(signal, "signal"),
            patch.object(Path, "read_text", return_value="16384"),
            patch("builtins.print"),
            patch.object(boot, "check_dash") as check,
            patch.object(boot, "write_verified") as write,
            patch.object(os, "pread", side_effect=[before, after]),
        ):
            boot.device("healthy")
            boot.device("healthy")
            write.assert_called_once_with(999, before, after)
            self.assertEqual(check.call_count, 2)

    def test_rejects_other_images_even_with_valid_crc(self):
        for index, value in [
            (0, 1),
            (4, 2),
            (8, 14),
            (9, 0),
            (9, 7),
            (10, 1),
            (11, 1),
            (12, 13),
            (13, 6),
            (14, 0),
            (27, 1),
        ]:
            with (
                self.subTest(index=index, value=value),
                self.assertRaises(RuntimeError),
            ):
                boot.confirmed(modified(index, value))
        for data in (
            image(boot.RELEASE),
            image()[:-1],
            image()[:-1] + b"X",
            b"X" + image()[1:],
        ):
            with self.assertRaises(RuntimeError):
                boot.confirmed(data)

    @unittest.skipUnless(hasattr(os, "pwrite"), "Linux device I/O")
    def test_bounded_write_rechecks_snapshot_and_rolls_back_on_error(self):
        before, after = image(), image(SUCCESS)
        with tempfile.TemporaryFile() as f:
            f.write(before)
            f.flush()
            fd = f.fileno()
            with patch.object(os, "pwrite", wraps=os.pwrite) as write:
                boot.write_verified(fd, before, after)
                write.assert_called_once_with(fd, SUCCESS, 2048)
                with self.assertRaises(RuntimeError):
                    boot.write_verified(fd, before, after)
                self.assertEqual(write.call_count, 1)
            boot.write_verified(fd, after, before)
            with (
                patch.object(os, "fsync", side_effect=[OSError(), None]),
                self.assertRaises(OSError),
            ):
                boot.write_verified(fd, before, after)
            self.assertEqual(os.pread(fd, len(before), 0), before)

    def test_running_dash_uses_current_process_grid_and_inputs(self):
        files = {
            "/proc/cmdline": ARGS,
            "/etc/superbird/version": "SHORT_VERSION v8.9.2-release",
            "/run/blood-thing-service.pid": "123",
            "/proc/456/stat": "456 (blood-thing) S 123 " + "0 " * 17 + "420",
            "/run/blood-thing.log": "FIRST_SWAP\t4.350\tgrid",
        }

        def output(args, **kwargs):
            if args[0] == "supervisorctl":
                return b"blood-thing   RUNNING   pid 123, uptime 0:00:07"
            return b"777 456"

        def link(path):
            if str(path).startswith("/proc/777/"):
                raise FileNotFoundError()
            if path.name == "exe":
                return "/installed/blood-thing"
            return "/dev/input/event" + path.name

        with (
            patch.object(boot.subprocess, "check_output", output),
            patch.object(Path, "read_text", lambda p: files[str(p)]),
            patch.object(
                Path, "read_bytes", lambda p: b"./blood-thing\0--standalone\0"
            ),
            patch.object(Path, "resolve", return_value="/installed/blood-thing"),
            patch.object(
                Path, "iterdir", return_value=[Path(str(i)) for i in range(3)]
            ) as fds,
            patch.object(Path, "is_file", return_value=True),
            patch.object(os, "readlink", link),
            patch.object(os, "sysconf", return_value=100),
        ):
            boot.check_dash()
            for args in [
                ARGS.replace("_a", "_b"),
                ARGS.replace("p14", "p15"),
                ARGS + " root=bad",
            ]:
                files["/proc/cmdline"] = args
                with self.assertRaises(RuntimeError):
                    boot.check_dash()
            files["/proc/cmdline"] = ARGS
            files["/run/blood-thing.log"] = "FIRST_SWAP 3.9 grid\nFIRST_SWAP 4.4 app"
            with self.assertRaises(RuntimeError):
                boot.check_dash()
            files["/proc/456/stat"] = files["/proc/456/stat"].replace("S 123", "S 1")
            files["/run/shift-early.pid"] = "456 420"
            files["/run/shift-early.log"] = "FIRST_SWAP 4.5 grid"
            boot.check_dash()
            fds.return_value = [Path("1"), Path("2")]
            with self.assertRaises(RuntimeError):
                boot.check_dash()


class Host(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "backups"
        self.backup = image()
        self.args = ARGS
        self.calls = []
        self.ask = Mock(return_value="CONFIRM")
        self.digest = boot.sha(self.backup)
        self.result = boot.sha(image(SUCCESS))

    def adb(self, adb, serial, verb, command, *args):
        self.calls.append(command)
        if command == boot.STATUS:
            return FIRST.hex() + " " + self.digest + "\n" + self.args
        if "mktemp" in command:
            return "/var/blood-stage-abcdef"
        if "boot_record.py backup " in command:
            return self.digest
        if verb == "pull":
            Path(args[0]).write_bytes(self.backup)
        if "boot_record.py confirm " in command:
            self.ask.assert_called_once()
            return self.result

    def run_host(self, setting="confirm"):
        with patch.object(standalone, "adb_command", self.adb), patch("builtins.print"):
            return boot.configure("adb", "unit", setting, self.root, self.ask)

    def test_status_and_wrong_slot_never_stage_or_write(self):
        self.args = ARGS.replace("_a", "_b")
        self.assertFalse(self.run_host("status"))
        with self.assertRaises(RuntimeError):
            self.run_host()
        self.assertEqual(self.calls, [boot.STATUS, boot.STATUS])
        self.ask.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_backup_must_verify_before_prompt(self):
        self.backup = b"broken"
        with self.assertRaises(RuntimeError):
            self.run_host()
        self.ask.assert_not_called()
        self.assertFalse(any("boot_record.py confirm " in cmd for cmd in self.calls))

    def test_cancel_after_verified_private_backup(self):
        self.ask.return_value = "no"
        self.assertFalse(self.run_host())
        (backup,) = self.root.glob("boot-record-*/misc.dump")
        self.assertEqual(backup.read_bytes(), self.backup)
        if os.name == "posix":
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
            self.assertEqual(backup.parent.stat().st_mode & 0o777, 0o700)
        self.assertTrue(
            (backup.parent / "SHA256SUMS").read_text().startswith(self.digest)
        )
        self.assertFalse(any("boot_record.py confirm " in cmd for cmd in self.calls))

    def test_confirm_requires_exact_readback(self):
        self.assertTrue(self.run_host())
        self.ask.reset_mock()
        self.result = "unverified"
        with self.assertRaisesRegex(RuntimeError, "Do not reboot"):
            self.run_host()


if __name__ == "__main__":
    unittest.main()
