"""Small synthetic partitions only. Never import or enumerate USB."""

import contextlib
import io
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from . import firmware as f
else:
    import firmware as f


def env(release):
    return (
        b"active_slot=_a\ndisplay_width=800\ndisplay_height=480\nfirstboot="
        + (b"1" if release else b"0")
        + b"\n"
    )


def image(k, release=False):
    b = bytearray(f.SIZES[k][0])
    b[-1] = 1 if release else 2
    if k.startswith("system") or k in ("settings", "data"):
        b[1080:1082] = b"\x53\xef"
    if k.startswith("boot_"):
        b[:8] = b"ANDROID!"
    if k.startswith("vbmeta"):
        b[:4] = b"AVB0"
    if k == "env":
        raw = env(release).replace(b"\n", b"\0")
        b[4 : 4 + len(raw)] = raw
        b[:4] = struct.pack("<I", zlib.crc32(b[4:]))
    return bytes(b)


class Device:
    port = "1-2"

    def __init__(self):
        self.data = {k: image(k) for k in f.ALL}
        self.writes = []
        self.reads = []
        self.broken = False

    def size(self, k):
        return len(self.data[k])

    def guard(self):
        pass

    def dump(self, k, path):
        self.reads.append(k)
        path.write_bytes(self.data[k] + (b"!" if self.broken and self.writes else b""))

    def write(self, k, path):
        self.writes.append(k)
        self.data[k] = path.read_bytes()


class Tests(unittest.TestCase):
    def setUp(self):
        ctx = contextlib.ExitStack()
        self.addCleanup(ctx.close)
        self.tmp = Path(ctx.enter_context(tempfile.TemporaryDirectory()))
        self.root = self.tmp / "copy"
        self.zip = self.tmp / "release.zip"
        ctx.enter_context(contextlib.redirect_stdout(io.StringIO()))
        ctx.enter_context(
            patch.dict(f.SIZES, {k: (65536 if k == "env" else 2048,) for k in f.ALL})
        )
        self.dev = Device()
        ctx.enter_context(patch.object(f, "connect", return_value=self.dev))
        ctx.enter_context(
            patch.object(f.importlib.metadata, "version", return_value="test")
        )
        ctx.enter_context(patch.object(f, "label", return_value="unit-1"))
        f.backup(self.dev, self.root)
        self.archive()
        ctx.enter_context(
            patch.object(
                f,
                "RELEASE_MARKERS",
                {
                    k: f.hashlib.sha256(image(k, True)).hexdigest()
                    for k in ("fip_a", "logo")
                },
            )
        )
        ctx.enter_context(patch.object(f, "ARCHIVE_SIZE", self.zip.stat().st_size))
        ctx.enter_context(patch.object(f, "ARCHIVE_SHA", f.digest(self.zip)))
        self.answer = ctx.enter_context(
            patch.object(
                f, "ask", side_effect=lambda s: s.split("Type ")[1].split(" to ")[0]
            )
        )

    def archive(self, extra=None):
        with zipfile.ZipFile(self.zip, "w") as z:
            for k in f.FLASH:
                b = image(k, True)
                if k == "bootloader":
                    b += bytes(len(b))
                z.writestr(f.filename(k), b)
            z.writestr("env.txt", env(True))
            if extra:
                z.writestr(extra, b"bad")

    def run_action(self, name="flash"):
        f.install(name, self.root, self.zip if name == "flash" else None, None)

    def test_reject_non_burn_and_ambiguous_endpoints(self):
        burn = SimpleNamespace(product="M8-CHIP", bus=1, address=2)
        rom = SimpleNamespace(product="GX-CHIP", bus=1, address=2)
        self.assertEqual(
            f.endpoint_of(lambda **q: [burn] if q.get("find_all") else None), (1, 2)
        )
        for devices in ([], [burn, burn], [rom], [burn, rom]):
            with self.assertRaises(f.Failure):
                f.endpoint_of(
                    lambda devices=devices, **q: devices if q.get("find_all") else None
                )

    def test_device_changed_during_confirmation(self):
        def unplug(prompt):
            def gone():
                raise f.Failure("Device disconnected")

            self.dev.guard = gone
            return prompt.split("Type ")[1].split(" to ")[0]

        self.answer.side_effect = unplug
        with self.assertRaises(f.Failure):
            self.run_action()
        self.assertFalse(self.dev.writes)

    def test_roundtrip(self):
        for k in f.ALL:
            self.assertEqual(self.dev.reads.count(k), 2)
        before = f.digest(self.root / "SHA256SUMS")
        self.run_action()
        self.assertEqual(tuple(self.dev.writes), f.FLASH)
        self.assertEqual(self.dev.reads[-len(f.FLASH) :], list(f.FLASH))
        self.run_action("restore")
        self.assertEqual(self.dev.data, Device().data)
        self.assertEqual(self.dev.writes[-1], "bootloader")
        self.assertEqual(f.digest(self.root / "SHA256SUMS"), before)
        f.verify(self.root)

    def test_never_overwrite(self):
        with self.assertRaises(f.Failure):
            f.backup(self.dev, self.root)
        f.verify(self.root)

    def test_mismatched_device_or_label(self):
        self.dev.data["settings"] = bytes(2048)
        with self.assertRaises(f.Failure):
            self.run_action()
        with (
            patch.object(f, "label", return_value="unit-2"),
            self.assertRaises(f.Failure),
        ):
            self.run_action("restore")
        self.assertFalse(self.dev.writes)

    def test_unrecognized_device_class(self):
        self.dev.data["logo"] = self.dev.data["fip_a"] = bytes(2048)
        with self.assertRaises(f.Failure):
            self.run_action("restore")
        self.assertFalse(self.dev.writes)

    def test_recovery_after_one_interrupted_partition(self):
        self.dev.data["fip_a"] = bytes(2048)
        self.run_action("restore")
        self.assertEqual(self.dev.data, Device().data)

    def test_cancel(self):
        self.answer.side_effect = lambda _: "yes"
        with self.assertRaises(f.Failure):
            self.run_action()
        self.assertFalse(self.dev.writes)

    def test_bad_backup(self):
        (self.root / "partitions" / "logo.dump").write_bytes(bytes(2048))
        with self.assertRaises(f.Failure):
            self.run_action()
        self.assertFalse(self.dev.writes)

    def test_legacy_requires_two_attestations(self):
        manifest = self.root / "SHA256SUMS"
        manifest.write_text(
            "".join(
                line
                for line in manifest.read_text().splitlines(True)
                if line.strip().split()[-1] not in f.EXTRA
            )
        )
        (self.root / "identity").unlink()
        (self.root / "readback.txt").write_text("\n".join(f.attest(f.FLASH)))
        self.assertTrue(f.verify(self.root)[1])
        self.run_action("restore")
        self.assertEqual(self.answer.call_count, 2)

    def test_bad_readback_stops_immediately(self):
        self.dev.broken = True
        with self.assertRaises(f.Failure):
            self.run_action()
        self.assertEqual(self.dev.writes, [f.FLASH[0]])
        f.verify(self.root)

    def test_changed_archive_and_unexpected_member(self):
        self.archive("../unsafe")
        with self.assertRaises(f.Failure):
            self.run_action()
        with (
            patch.object(f, "ARCHIVE_SIZE", self.zip.stat().st_size),
            patch.object(f, "ARCHIVE_SHA", f.digest(self.zip)),
            self.assertRaises(f.Failure),
        ):
            self.run_action()
        self.assertFalse(self.dev.writes)

    def test_partial_backup_has_no_completion_marker(self):
        target = self.tmp / "interrupted"
        original = self.dev.dump

        def changed(k, path):
            original(k, path)
            self.dev.data[k] = bytes(len(self.dev.data[k]))

        with (
            patch.object(self.dev, "dump", side_effect=changed),
            self.assertRaises(f.Failure),
        ):
            f.backup(self.dev, target)
        self.assertFalse((target / "SHA256SUMS").exists())


if __name__ == "__main__":
    unittest.main()
