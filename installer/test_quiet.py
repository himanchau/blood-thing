"""Synthetic boot environments, no device or host settings access."""

import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import quiet
else:
    import quiet


def image(args=b"base", extra=b"", first=b"0"):
    raw = (
        b"initargs="
        + args
        + b"\0storeargs=store\0active_slot=_a\0firstboot="
        + first
        + b"\0"
        + extra
    ).ljust(quiet.BLOCK - 4, b"\0")
    return (struct.pack("<I", zlib.crc32(raw)) + raw).ljust(quiet.SIZE, b"\0")


class QuietBoot(unittest.TestCase):
    def setUp(self):
        for key, value in (("INIT", b"base"), ("STORE", b"store")):
            p = patch.object(quiet, key, quiet.sha(value))
            p.start()
            self.addCleanup(p.stop)

    def test_round_trip_and_protected_data(self):
        src = image()
        dest = image(b"base quiet")
        quiet.verify_change(src, dest, "enable")
        quiet.verify_change(dest, src, "disable")
        for bad in (
            src,
            dest[:-1],
            dest[:-1] + b"x",
            image(b"base quiet", b"test=value\0"),
            image(b"custom"),
            image(b"base quiet quiet"),
            image(first=b"1"),
            image(extra=b"firstboot=0\0"),
            bytes([dest[0] ^ 1]) + dest[1:],
        ):
            with self.assertRaises(RuntimeError):
                quiet.verify_change(src, bad, "enable")

    def test_writes_only_after_verified_private_backup_and_confirmation(self):
        if __package__:
            from . import standalone
        else:
            import standalone

        src = image()
        dst = image(b"base quiet")
        for confirm, corrupt in [(True, False), (False, False), (True, True)]:
            writes = []

            def run(
                adb, serial, action, command, *rest, writes=writes, corrupt=corrupt
            ):
                if action == "push" or command.startswith("rm -f "):
                    return ""
                if action == "pull":
                    Path(rest[0]).write_bytes(dst if writes or corrupt else src)
                    return ""
                if "mktemp" in command:
                    return "/var/blood-stage-abc123"
                if "sha256sum /dev/env" in command:
                    return quiet.sha(dst if writes else src)
                if command.endswith("status -"):
                    return "ORIGINAL verbose"
                self.assertTrue(command.endswith("enable " + quiet.sha(src)))
                writes.append(True)
                return "VERIFIED"

            with (
                tempfile.TemporaryDirectory() as tmp,
                patch.object(standalone, "adb_command", run),
            ):

                def ask(prompt, confirm=confirm, tmp=tmp):
                    self.assertEqual(
                        next(Path(tmp).glob("*/before.dump")).read_bytes(), src
                    )
                    return "QUIET" if confirm else ""

                if corrupt:
                    with self.assertRaises(RuntimeError):
                        quiet.configure("adb", "paired", "enable", Path(tmp), ask)
                else:
                    quiet.configure("adb", "paired", "enable", Path(tmp), ask)
                self.assertEqual(len(writes), int(confirm and not corrupt))
