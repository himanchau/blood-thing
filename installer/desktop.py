"""Prepare artwork locally and install the native desktop on a paired unit."""

import struct
import tempfile
import zlib
from pathlib import Path

if __package__:
    from . import standalone as api
else:
    import standalone as api

MARKS = ("dial", "eyes", "pulse", "aperture", "loop", "beacon", "index", "twin", "dash")
PNG = b"\x89PNG\r\n\x1a\n"


def chunk(tag, data):
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data))
    )


def artwork(name):
    """Decode a bounded, opaque 800x480 RGB PNG. Strip metadata before upload."""
    if name == "shift":  # Preset name accepted by earlier installer versions
        name = "eyes"
    path = (
        api.HERE / "marks" / (name + ".png")
        if name in MARKS
        else Path(name).expanduser()
    )
    if path.stat().st_size > 2_000_000:
        raise ValueError("Use a PNG smaller than 2 MB")
    data = path.read_bytes()
    header = struct.pack(">IIBBBBB", 800, 480, 8, 2, 0, 0, 0)
    prefix = PNG + chunk(b"IHDR", header)
    if not data.startswith(prefix):
        raise ValueError(
            "Choose a preset or an 800 × 480 non-interlaced 8-bit RGB PNG without alpha"
        )
    pos = len(prefix)
    packed = bytearray()
    while pos + 12 <= len(data):
        size = int.from_bytes(data[pos : pos + 4], "big")
        tag = data[pos + 4 : pos + 8]
        part = data[pos + 8 : pos + 8 + size]
        if data[pos : pos + size + 12] != chunk(tag, part):
            raise ValueError("PNG checksum mismatch")
        if tag == b"IDAT":
            packed.extend(part)
        pos += 12 + size
        if tag == b"IEND":
            break
    dec = zlib.decompressobj()
    try:
        raw = dec.decompress(bytes(packed), 2401 * 480 + 1)
    except zlib.error as exc:
        raise ValueError("Corrupt PNG image data") from exc
    if not dec.eof or len(raw) != 2401 * 480 or not data.endswith(chunk(b"IEND", b"")):
        raise ValueError("Invalid PNG scanlines")
    # Undo the five standard PNG row filters, then rotate for the physical
    # 480x800 panel. The boot resource stores bottom-up RGB565 scanlines.
    panel = bytearray(768000)
    prev = bytearray(2400)
    for y in range(480):
        off = y * 2401
        kind = raw[off]
        row = bytearray(raw[off + 1 : off + 2401])
        if kind > 4:
            raise ValueError("Unknown PNG row filter")
        if kind:
            for i, value in enumerate(row):
                left = row[i - 3] if i >= 3 else 0
                up = prev[i]
                if kind == 4:
                    diag = prev[i - 3] if i >= 3 else 0
                    a, b, c = (
                        abs(up - diag),
                        abs(left - diag),
                        abs(left + up - 2 * diag),
                    )
                    bias = left if a <= b and a <= c else up if b <= c else diag
                else:
                    bias = left if kind == 1 else up if kind == 2 else (left + up) // 2
                row[i] = (value + bias) & 255
        for x in range(800):
            i = 3 * x
            rgb = (row[i] >> 3) << 11 | (row[i + 1] >> 2) << 5 | row[i + 2] >> 3
            struct.pack_into("<H", panel, 2 * ((799 - x) * 480 + 479 - y), rgb)
        prev = row
    return prefix + chunk(b"IDAT", bytes(packed)) + chunk(b"IEND", b""), bytes(panel)


def active(adb, serial):
    return (
        api.adb_command(
            adb,
            serial,
            "shell",
            "test -f /etc/supervisor.d/blood-thing-native.conf && echo native || echo compatibility",
        )
        == "native"
    )


def configure(adb, serial, action, mark=None, check=False):
    if action not in (
        "enable",
        "disable",
        "usb-enable",
        "usb-disable",
        "usb-status",
        "early-enable",
        "early-disable",
        "early-status",
    ):
        raise RuntimeError("Unknown startup operation")
    if not api.status(adb, serial)["installed"] and action not in (
        "usb-status",
        "usb-disable",
        "early-disable",
        "early-status",
    ):
        raise RuntimeError("Install standalone startup first")
    payload = {"desktop-device.py": api.script("desktop-device.py")}
    if action == "enable":
        payload["startup.png"], payload["panel.bin"] = artwork(mark)

    def run(*args):
        return api.adb_command(adb, serial, *args)

    stage = run("shell", "umask 077; mktemp -d /var/blood-stage-XXXXXX")
    if not api.STAGE.fullmatch(stage):
        raise RuntimeError("Invalid staging directory")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            files = []
            for name, data in payload.items():
                path = Path(tmp) / name
                path.write_bytes(data)
                files.append(str(path))
            run("push", *files, stage + "/")
        cmd = "cd " + stage
        for name, data in payload.items():
            cmd += f" && test \"$(sha256sum {name} | cut -d' ' -f1)\" = {api.sha(data)}"
        for step in ["check"] if check else ["check", "apply"]:
            out = run(
                "shell", cmd + f" && python3 -IB desktop-device.py {action} {step}"
            )
            if action == "early-status" and out in ("EARLY", "ORIGINAL", "PARTIAL"):
                return out
            if action == "usb-status" and out in ("FAST", "ORIGINAL"):
                return out
            if out != ("CHECKED" if step == "check" else "COMMITTED"):
                raise RuntimeError(
                    "Could not verify the desktop change. Keep USB connected."
                )
    finally:
        run(
            "shell",
            f"cd {stage} && rm -f {' '.join(payload)} preview.conf check.conf && cd /var && rmdir {stage}",
        )
