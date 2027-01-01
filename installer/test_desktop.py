"""Native desktop tests use regular files and never access USB or real mounts."""

import hashlib
import importlib.util
import os
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import desktop
else:
    import desktop


class Artwork(unittest.TestCase):
    def test_presets(self):
        images = set()
        for name in desktop.MARKS:
            png, panel = desktop.artwork(name)
            self.assertEqual(len(panel), 480 * 800 * 2)
            self.assertTrue(png.startswith(desktop.PNG))
            images.add(hashlib.sha256(panel).digest())
            if name in ("eyes", "dash"):
                self.assertIn(
                    hashlib.sha256(png).hexdigest(),
                    desktop.api.script(desktop.api.SERVICE).decode(),
                )
        self.assertEqual(len(images), len(desktop.MARKS))
        self.assertEqual(desktop.artwork("shift"), desktop.artwork("eyes"))

    def test_custom_image_panel_orientation_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "own.png"
            raw = bytearray(2401 * 480)
            raw[1] = 255
            raw[-1] = 255
            p.write_bytes(
                desktop.PNG
                + desktop.chunk(
                    b"IHDR", struct.pack(">IIBBBBB", 800, 480, 8, 2, 0, 0, 0)
                )
                + desktop.chunk(b"IDAT", zlib.compress(raw))
                + desktop.chunk(b"IEND", b"")
            )
            _, panel = desktop.artwork(str(p))
            self.assertEqual(panel[-2:], b"\x00\xf8")
            self.assertEqual(panel[:2], b"\x1f\x00")
            p.write_bytes(p.read_bytes()[:-2])
            with self.assertRaises(ValueError):
                desktop.artwork(str(p))


@unittest.skipUnless(os.name == "posix", "POSIX device code")
class Desktop(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "device", Path(__file__).with_name("desktop-device.py")
        )
        self.d = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.d)

    def test_only_bootup_bitmap_and_crc_change(self):
        d = self.d
        baseline = bytes([41]) * (d.END + 300)
        with self.assertRaises(RuntimeError):
            d.logo(baseline, bytes(768000))
        d.VENDOR = d.digest(baseline)
        with self.assertRaises(RuntimeError):
            d.logo(baseline, b"short")
        expected = d.logo(baseline, bytes(768000))
        self.assertEqual(expected[: d.CRC], baseline[: d.CRC])
        self.assertEqual(expected[d.CRC + 4 : d.START], baseline[d.CRC + 4 : d.START])
        self.assertEqual(expected[d.END :], baseline[d.END :])
        self.assertEqual(
            struct.unpack_from("<I", expected, d.CRC)[0],
            zlib.crc32(expected[d.BMP : d.END]),
        )
        with tempfile.TemporaryFile() as fake:
            fake.write(baseline)
            fake.flush()
            d.write_logo(fake.fileno(), expected)
            d.write_logo(fake.fileno(), baseline)
            fake.seek(0)
            self.assertEqual(fake.read(), baseline)
            with (
                patch.object(d.os, "pwrite", return_value=1),
                self.assertRaises(RuntimeError),
            ):
                d.write_logo(fake.fileno(), expected)

    def test_refuse_unsupported_configuration_before_writing(self):
        d = self.d
        with tempfile.TemporaryDirectory() as tmp:
            d.CONF = Path(tmp) / "fixture.conf"
            d.WESTON = Path(tmp) / "display.ini"
            d.WESTON.write_bytes(b"unrecognized")
            with (
                patch.object(d, "readonly", return_value=True),
                patch.object(d.os, "getuid", return_value=0),
                patch.object(d.subprocess, "check_call") as mount,
                self.assertRaises(RuntimeError),
            ):
                d.change(True, False)
            mount.assert_not_called()

    def test_early_start_is_reversible_and_recovers_interrupted_changes(self):
        d = self.d
        original = b"#!/bin/sh\n" + d.WESTON_LINE + b"\n"
        d.COMPOSITOR_SHA = d.digest(original)
        with tempfile.TemporaryDirectory() as tmp:
            d.BASE = Path(tmp)
            d.COMPOSITOR = d.BASE / "S51Weston"
            d.COMPOSITOR.write_bytes(original)
            d.HOOK = d.BASE / "S09shift"
            d.EGL_CONFIG = d.BASE / "egl"
            d.EGL_CONFIG.write_bytes(b"wayland_drm\n")
            d.CONF = d.BASE / "native.conf"
            d.CONF.write_bytes(d.OVERRIDE)
            (d.BASE / "current").mkdir()
            (d.BASE / "current/standalone-service.sh").write_bytes(
                desktop.api.script(desktop.api.SERVICE)
            )
            d.USB = d.BASE / "usb"
            d.USB_SHA = d.digest(d.USB_SLEEP)
            d.USB.write_bytes(d.USB_WAIT)
            with (
                patch.object(d, "readonly", return_value=True),
                patch.object(d.os, "getuid", return_value=0),
                patch.object(d.os, "sync"),
                patch.object(d.subprocess, "check_call") as invoke,
            ):
                d.early_change("early-enable", True)
                invoke.assert_not_called()
                self.assertFalse(d.HOOK.exists())
                d.early_change("early-enable", False)
                self.assertEqual(d.HOOK.read_bytes(), d.EARLY)
                self.assertIn(d.GUARD, d.COMPOSITOR.read_bytes())
                legacy = original.replace(d.WESTON_LINE, d.LEGACY_GUARD + d.WESTON_LINE)
                self.assertEqual(d.early_images(legacy), (original, d.COMPOSITOR.read_bytes()))
                self.assertIn(b"DASH_KMS_GUARD", d.GUARD)
                self.assertIn(b"/run/dash-wayland", d.GUARD)
                self.assertEqual((d.BASE / "vendor-S51Weston").read_bytes(), original)
                with self.assertRaises(RuntimeError):
                    d.usb_change(False, False)
                d.early_change("early-enable", False)
                invoke.assert_called_once()
                d.HOOK.unlink()
                d.early_change("early-disable", False)
                self.assertEqual(d.COMPOSITOR.read_bytes(), original)
                real = d.replace

                def fail_hook(path, data, mode):
                    real(path, data, mode)
                    if path == d.HOOK:
                        raise RuntimeError("simulated readback failure")

                with (
                    patch.object(d, "replace", fail_hook),
                    self.assertRaises(RuntimeError),
                ):
                    d.early_change("early-enable", False)
                self.assertFalse(d.HOOK.exists())
                self.assertEqual(d.COMPOSITOR.read_bytes(), original)
                d.HOOK.write_bytes(b"someone else's hook")
                with self.assertRaises(RuntimeError):
                    d.early_change("early-disable", False)
                self.assertEqual(d.HOOK.read_bytes(), b"someone else's hook")

    def test_usb_roundtrip_and_readback_failure(self):
        d = self.d
        original = b"#!/bin/sh\n" + d.USB_SLEEP + b"echo other-branch\n"
        d.USB_SHA = d.digest(original)
        with self.assertRaises(RuntimeError):
            d.usb_images(original + b"changed")
        with tempfile.TemporaryDirectory() as tmp:
            d.BASE = Path(tmp)
            d.CONF = d.BASE / "native.conf"
            d.CONF.write_bytes(d.OVERRIDE)
            d.USB = d.BASE / "fixture.sh"
            d.USB.write_bytes(original)
            with (
                patch.object(d, "readonly", return_value=True),
                patch.object(d.os, "getuid", return_value=0),
                patch.object(d.os, "sync"),
                patch.object(d.subprocess, "check_call") as invoke,
            ):
                d.usb_change(True, True)
                invoke.assert_not_called()
                d.usb_change(True, False)
                self.assertEqual(
                    d.USB.read_bytes(), original.replace(d.USB_SLEEP, d.USB_WAIT)
                )
                self.assertEqual(
                    (d.BASE / "vendor-usbgadget.sh").read_bytes(), original
                )
                d.usb_change(False, False)
                self.assertEqual(d.USB.read_bytes(), original)
                invoke.side_effect = [None, RuntimeError("simulated readback failure")]
                with self.assertRaises(RuntimeError):
                    d.usb_change(True, False)
                self.assertEqual(d.USB.read_bytes(), original)

    def test_usb_wait_immediate_delayed_and_bounded(self):
        d = self.d
        code = (
            d.USB_WAIT.decode()
            .replace("/dev/usb-ffs/adb", "adb")
            .replace("/sys/class/udc", "udc")
        )
        for ready, expected in ((0, 0), (3, 3), (99, 60)):
            with tempfile.TemporaryDirectory() as tmp:
                script = (
                    """
mkdir adb udc
touch adb/ep1 udc/controller
count=0
check() { if [ "$count" -eq "$1" ]; then touch adb/ep2; fi; }
check "$ready"
sleep() {
    [ "$1" = 0.05 ] || exit 2
    count=$((count + 1))
    check "$ready"
}
"""
                    + code
                    + 'echo "$count"'
                )
                out = d.subprocess.check_output(
                    ["/bin/sh", "-ec", "ready=" + str(ready) + "\n" + script],
                    cwd=tmp,
                    timeout=3,
                )
                self.assertEqual(int(out), expected)
