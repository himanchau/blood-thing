"""Provision the paired Car Thing over a trusted USB cable, without radio scans."""

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
RADIO = LOCAL / "radio.json"
MARKER = LOCAL / "standalone"
BASE = "/var/blood-thing"
ADDRESS = (
    "gdbus call --system --dest org.bluez --object-path /org/bluez/hci0 "
    "--method org.freedesktop.DBus.Properties.Get org.bluez.Adapter1 Address"
)
CHECK = """set -eu
umask 077
cd /var/blood-thing
test ! -L /var/blood-thing
test "$(stat -c '%u:%a' .)" = 0:700
test ! -L bridge.key
if test -e bridge.key; then
  test -f bridge.key && test "$(stat -c '%u:%a:%s:%h' bridge.key)" = 0:600:32:1 || exit 1
fi
exec 8>/run/blood-thing-service.lock
flock -n 8 || exit 1
"""


def fingerprint(serial):
    return hashlib.sha256(serial.encode()).hexdigest()


def replace(path, data):
    path.parent.mkdir(exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def mark(serial):
    replace(MARKER, (fingerprint(serial) + "\n").encode())


def marked(serial):
    return bool(
        serial
        and MARKER.is_file()
        and MARKER.read_text().strip() == fingerprint(serial)
    )


def invoke(adb, serial, *args):
    result = subprocess.run(
        [adb, "-s", serial, *args], capture_output=True, timeout=18, check=False
    )
    if result.returncode:
        raise RuntimeError("Bluetooth provisioning stopped. Check the USB connection.")
    return result.stdout.decode().strip()


def radio_address(adb, serial):
    text = invoke(adb, serial, "shell", ADDRESS)
    matches = re.findall(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", text)
    if len(matches) != 1 or matches[0] in ("00:00:00:00:00:00", "FF:FF:FF:FF:FF:FF"):
        raise RuntimeError(
            "No Bluetooth address available. Leave the shell in USB-only mode."
        )
    return matches[0].upper()


def prepare():
    if sys.platform == "darwin":
        with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
            helper = Path(tmp) / "rfcomm-mac"
            subprocess.run(
                [
                    "/usr/bin/clang",
                    "-fobjc-arc",
                    "-O2",
                    "-Wall",
                    "-Werror",
                    "-framework",
                    "Foundation",
                    "-framework",
                    "IOBluetooth",
                    "-framework",
                    "CoreBluetooth",
                    "-Wl,-sectcreate,__TEXT,__info_plist,bridge/rfcomm.plist",
                    "bridge/rfcomm.m",
                    "-o",
                    helper,
                ],
                cwd=ROOT,
                check=True,
            )
            helper.chmod(0o700)
            helper.replace(LOCAL / "rfcomm-mac")
    elif sys.platform == "linux":
        import socket

        if not hasattr(socket, "BTPROTO_RFCOMM"):
            raise RuntimeError("Use a Python build with Bluetooth RFCOMM support.")
    elif sys.platform != "win32":
        raise RuntimeError("Unsupported Bluetooth platform.")


def provision(adb, serial):
    if not marked(serial):
        raise RuntimeError("Install standalone mode on this device first.")
    address = radio_address(adb, serial)
    prepare()
    key = secrets.token_bytes(32)
    payload = {
        "unit": fingerprint(serial),
        "address": address,
        "python": sys.executable,
        "key": key.hex(),
    }
    # Only the protected directory and the digest cross the shell interface.
    # ADB sync carries the raw bytes, never process arguments or logs.
    temp = invoke(
        adb, serial, "shell", CHECK + "mktemp -d /var/blood-thing/pair-XXXXXX"
    )
    if not re.fullmatch(r"/var/blood-thing/pair-[a-zA-Z0-9]{6}", temp):
        raise RuntimeError(
            "Could not reserve a private directory. Exit the standalone deck with Back."
        )
    try:
        with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
            file = Path(tmp) / "key"
            replace(file, key)
            invoke(adb, serial, "push", str(file), temp + "/key")
        digest = hashlib.sha256(key).hexdigest()
        result = invoke(
            adb,
            serial,
            "shell",
            CHECK
            + f"""
test ! -L {temp}/key
chmod 600 {temp}/key
test "$(stat -c '%u:%a:%s:%h' {temp}/key)" = 0:600:32:1
test "$(sha256sum {temp}/key | cut -d' ' -f1)" = {digest}
mv -Tf {temp}/key bridge.key
sync
test "$(sha256sum bridge.key | cut -d' ' -f1)" = {digest}
echo PAIRED""",
        )
        if result != "PAIRED":
            raise RuntimeError(
                "Pairing failed. Verify the standalone installation and retry."
            )
        replace(RADIO, json.dumps(payload).encode())
    finally:
        invoke(
            adb,
            serial,
            "shell",
            f"if test -f {temp}/key; then rm {temp}/key; fi; rmdir {temp}",
        )


def disable(adb, serial):
    result = invoke(
        adb,
        serial,
        "shell",
        CHECK
        + """
if test -f bridge.key; then rm bridge.key; fi
sync
test ! -e bridge.key
echo DISABLED""",
    )
    if result != "DISABLED":
        raise RuntimeError(
            "Exit the standalone deck with Back before removing Bluetooth."
        )
    RADIO.unlink(missing_ok=True)
