"""Standalone Supervisor install API. The setup wizard owns confirmation."""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUNDLE = HERE / "bundle"
PROGRAMS = ("blood-thing", "libwave.so", "blood-radio")
FILES = (*PROGRAMS, "catalog.tsv")
SERVICE = "standalone-service.sh"
INSTALLER = "standalone-install.sh"
CONF = "standalone.conf"
MANIFEST = "SHA256SUMS"
STAGE = re.compile(r"/var/blood-stage-[a-zA-Z0-9]{6}")
REGEX_ID = r"[0-9a-f]{64}|-"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def script(name):
    data = (HERE / name).read_bytes().replace(b"\r\n", b"\n")
    if name == SERVICE:
        # Ship the health check under the release checksum. The opt-in
        # marker on /var contains data only, never executable code.
        check = script("boot_record.py")
        if data.count(b"# EMBED_BOOT_RECORD") != 1 or b"SHIFT_CONFIRM" in check:
            raise RuntimeError("Invalid startup health check")
        data = data.replace(b"# EMBED_BOOT_RECORD", check.rstrip())
    return data


def check_bundle(*, include_apps=False):
    """Verify in memory. Only the checked bytes are sent to the device."""
    try:
        spec = json.loads((BUNDLE / "manifest.json").read_bytes())
        if spec["version"] != 1 or spec["target"] != "thinglabs-8.9.2-armhf":
            raise RuntimeError("Unsupported standalone bundle")
        assets = {}
        for name in (*FILES, "apps.json") if include_apps else FILES:
            path = BUNDLE / name
            data = path.read_bytes()
            if path.is_symlink() or sha(data) != spec["sha256"][name]:
                raise RuntimeError("Standalone bundle checksum mismatch for " + name)
            if name in PROGRAMS:
                if data[:6] != b"\x7fELF\x01\x01" or data[18:20] != b"\x28\x00":
                    raise RuntimeError("Expected ARM Linux executable " + name)
            elif name == "apps.json":
                apps = json.loads(data)
                if not isinstance(apps, list) or not apps:
                    raise RuntimeError("Unexpected portable app catalog format")
            elif (
                not data.startswith(b"B\t1\t")
                or b"\0" in data
                or not data.endswith(b"\n")
            ):
                raise RuntimeError("Unexpected standalone catalog format")
            assets[name] = data
        return assets
    except (OSError, KeyError, ValueError, TypeError) as e:
        raise RuntimeError(
            "Incomplete standalone bundle. Extract a fresh release."
        ) from e


def adb_command(adb, serial, *args):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", serial):
        raise RuntimeError("Expected one paired USB device")
    try:
        result = subprocess.run(
            [str(adb), "-s", serial, *args],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError("USB operation interrupted. Check standalone status.") from e
    output = result.stdout.strip()
    errors = [
        line
        for line in (output + "\n" + result.stderr).splitlines()
        if line.startswith("standalone:")
    ]
    if errors or result.returncode:
        raise RuntimeError(
            errors[-1] if errors else "USB operation failed. Check standalone status."
        )
    return output


def status(adb, serial):
    """Inspect only. Never upload files, open the radio key, or start services."""
    probe, marker, _ = script(INSTALLER).partition(b"# MUTATION\n")
    if not marker or b"exit 0" not in probe:
        raise RuntimeError("Invalid packaged preflight")
    command = "set -- status " + sha(script(CONF)) + " -\n" + probe.decode("ascii")
    reply = adb_command(adb, serial, "shell", command)
    match = re.fullmatch(
        rf"STATUS ([01]) ([01]) ([01]) ({REGEX_ID}) ({REGEX_ID})", reply
    )
    if not match:
        raise RuntimeError("Could not verify standalone status or read-only mount")
    installed, running, bluetooth, current, previous = match.groups()
    return {
        "installed": installed == "1",
        "running": running == "1",
        "bluetooth": bluetooth == "1",
        "current": None if current == "-" else current,
        "previous": None if previous == "-" else previous,
    }


def active_display(adb, serial):
    """Verify a running standalone release without opening a second EGL context."""
    state = status(adb, serial)
    if not state["installed"] and not state["running"]:
        return False
    if not (state["installed"] and state["running"] and state["current"]):
        raise RuntimeError(
            "Wait for the standalone display to start, then retry pairing."
        )
    probe = """set -eu
cd -P /var/blood-thing/current
pid=$(cat /run/blood-thing-service.pid)
case "$pid" in *[!0-9]*|'') exit 1;; esac
test "$(readlink /proc/$pid/cwd)" = "$PWD"
test -S /tmp/blood-thing.sock
test "$(sha256sum SHA256SUMS | cut -d' ' -f1)" = "${PWD##*/}"
sha256sum -cs SHA256SUMS
echo READY"""
    if adb_command(adb, serial, "shell", probe) != "READY":
        raise RuntimeError("Could not verify the running Dash release.")
    return True


def _change(adb, serial, action):
    payload = {INSTALLER: script(INSTALLER), CONF: script(CONF)}
    release = "-"
    if action == "install":
        package = check_bundle()
        package[SERVICE] = script(SERVICE)
        manifest = "".join(
            f"{sha(data)}  {name}\n" for name, data in package.items()
        ).encode("ascii")
        payload.update(package)
        payload[MANIFEST] = manifest
        release = sha(manifest)
    before = status(adb, serial)
    if before["running"]:
        raise RuntimeError("Hold Back to exit standalone before changing it.")
    if action == "rollback" and not (before["installed"] and before["previous"]):
        raise RuntimeError("No previous standalone version to restore.")
    stage = adb_command(
        adb, serial, "shell", "umask 077; mktemp -d /var/blood-stage-XXXXXX"
    )
    if not STAGE.fullmatch(stage):
        raise RuntimeError("Invalid staging directory")
    committed = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for name, data in payload.items():
                file = Path(tmp) / name
                file.write_bytes(data)
                paths.append(str(file))
            adb_command(adb, serial, "push", *paths, stage + "/")
        command = (
            f"cd {stage} && [ \"$(sha256sum {INSTALLER} | cut -d' ' -f1)\" = {sha(payload[INSTALLER])} ]"
            f" && /bin/sh {INSTALLER} {action} {sha(payload[CONF])} {release}"
        )
        committed = adb_command(adb, serial, "shell", command)
        if committed != "COMMITTED":
            raise RuntimeError("No install acknowledgement. Check standalone status.")
    finally:
        # The stage lives on /var. Never remove an arbitrary tree on the device.
        names = " ".join(payload)
        cleanup = f"cd {stage} && rm -f {names} link-current link-previous && cd /var && rmdir {stage}"
        try:
            adb_command(adb, serial, "shell", cleanup)
        except RuntimeError:
            if committed == "COMMITTED":
                raise
    after = status(adb, serial)
    expected = {"install": release, "uninstall": None, "rollback": before["previous"]}[
        action
    ]
    if after["installed"] != (action != "uninstall") or after["current"] != expected:
        raise RuntimeError("Unexpected standalone state after " + action)
    return after


def install(adb, serial):
    return _change(adb, serial, "install")


def uninstall(adb, serial):
    return _change(adb, serial, "uninstall")


def rollback(adb, serial):
    return _change(adb, serial, "rollback")
