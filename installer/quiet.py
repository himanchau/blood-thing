"""Opt-in quiet boot on the verified Thing Labs USB image. Never flash raw bytes."""

import hashlib
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ENV = Path("/dev/env")
TOOL = Path("/usr/bin/uenv")
SIZE = 8 * 1024 * 1024
BLOCK = 65536
INIT = "d78982cddb9ee322aaf3286d1fac1d7291305ba6302676c3d887f9e929aa8ee9"
STORE = "e4df528c668b44a03644495821584f62855a3b6e4210111a81a0c23d349012a8"
UENV = "b06e5e8fc8f2a3128693871d4f8b22536d0be3841c00246d6cc1a4a76a646a2e"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def inspect(data):
    require(len(data) == SIZE, "Unexpected boot settings size")
    require(
        zlib.crc32(data[4:BLOCK]) == struct.unpack("<I", data[:4])[0],
        "Invalid boot settings CRC",
    )
    content, end, _ = data[4:BLOCK].partition(b"\0\0")
    lines = content.split(b"\0")
    require(end and all(b"=" in line for line in lines), "Malformed boot settings")
    fields = dict(line.split(b"=", 1) for line in lines)
    require(
        len(fields) == len(lines)
        and fields.get(b"firstboot") == b"0"
        and fields.get(b"active_slot") in (b"_a", b"_b")
        and sha(fields.get(b"storeargs", b"")) == STORE,
        "Unexpected boot configuration",
    )
    args = fields.get(b"initargs", b"")
    quiet = args.endswith(b" quiet")
    base = args[:-6] if quiet else args
    require(sha(base) == INIT, "Unsupported boot arguments")
    return fields, base, quiet


def verify_change(before, after, setting):
    fields, base, _ = inspect(before)
    actual, _, enabled = inspect(after)
    fields[b"initargs"] = base + (b" quiet" if setting == "enable" else b"")
    require(
        enabled == (setting == "enable")
        and fields == actual
        and before[BLOCK:] == after[BLOCK:],
        "Boot settings readback failed",
    )


def device(setting, expected):
    import fcntl
    import signal

    require(setting in ("status", "enable", "disable"), "Unknown quiet boot operation")
    require(
        ENV.is_block_device()
        and not ENV.is_symlink()
        and Path("/sys/dev/block/179:4/size").read_text().strip() == "16384"
        and ENV.stat().st_rdev == os.makedev(179, 4)
        and sha(TOOL.read_bytes()) == UENV,
        "Unsupported boot settings layout",
    )
    with open("/run/blood-thing-desktop.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = ENV.read_bytes()
        fields, base, quiet = inspect(before)
        if setting == "status":
            active = b"quiet" in Path("/proc/cmdline").read_bytes().split()
            print("QUIET" if quiet else "ORIGINAL", "quiet" if active else "verbose")
            return
        require(sha(before) == expected, "Boot settings changed since backup")
        enable = setting == "enable"
        if enable != quiet:
            current = subprocess.check_output([str(TOOL), "get", "initargs"])
            require(fields[b"initargs"] in current, "Boot argument mismatch")
            for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, signal.SIG_IGN)
            desired = base + (b" quiet" if enable else b"")
            result = subprocess.run(
                [str(TOOL), "set", "initargs", desired.decode("ascii")],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            os.sync()
            require(result.returncode == 0, "Boot settings write failed")
        verify_change(before, ENV.read_bytes(), setting)
        print("VERIFIED")


def configure(adb, serial, setting, root, ask):
    if __package__:
        from . import standalone as api
    else:
        import standalone as api

    require(setting in ("enable", "disable", "status"), "Unknown quiet boot operation")

    def run(*args):
        return api.adb_command(adb, serial, *args)

    stage = run("shell", "umask 077; mktemp -d /var/blood-stage-XXXXXX")
    require(api.STAGE.fullmatch(stage), "Invalid staging directory")
    try:
        run("push", str(Path(__file__)), stage + "/quiet.py")
        cmd = (
            "cd "
            + stage
            + ' && test "$(sha256sum quiet.py | cut -c1-64)" = '
            + sha(Path(__file__).read_bytes())
            + " && python3 -IB quiet.py "
        )
        result = run("shell", cmd + "status -")
        require(
            result
            in ("QUIET quiet", "ORIGINAL verbose", "QUIET verbose", "ORIGINAL quiet"),
            "Could not validate boot settings",
        )
        stored, active = result.split()
        print("Saved setting", stored, "· running kernel", active)
        if setting == "status" or (stored == "QUIET") == (setting == "enable"):
            return
        require(not root.is_symlink(), "Unexpected backup path")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="boot-settings-", dir=str(root)))

        def save(name):
            target = folder / name
            image = stage + "/env.dump"
            digest = run(
                "shell",
                "umask 077; cat /dev/env > "
                + image
                + " && sha256sum /dev/env | cut -d' ' -f1",
            )
            run("pull", image, str(target))
            target.chmod(0o600)
            with target.open("rb+") as f:
                os.fsync(f.fileno())
            data = target.read_bytes()
            require(sha(data) == digest, "Boot settings backup mismatch")
            inspect(data)
            with (folder / "SHA256SUMS").open("a") as f:
                f.write(digest + "  " + name + "\n")
                f.flush()
                os.fsync(f.fileno())
            return data

        before = save("before.dump")
        require(
            inspect(before)[2] == (stored == "QUIET"), "Settings changed during backup"
        )
        print("Verified private boot settings backup in", folder)
        print(
            "This rewrites the boot environment. Keep a full firmware backup and USB power."
        )
        print("A failed write could prevent boot and require USB recovery.")
        if ask("Type QUIET to " + setting + " quiet boot.") != "QUIET":
            print("Cancelled.")
            return
        try:
            require(
                run("shell", cmd + setting + " " + sha(before)) == "VERIFIED",
                "Unverified settings",
            )
            verify_change(before, save("after.dump"), setting)
        except (Exception, KeyboardInterrupt) as exc:
            raise RuntimeError(
                "Do not reboot. Keep USB connected and check the boot settings backup."
            ) from exc
        print(
            "Verified the boot arguments and all other settings. Power cycle to apply."
        )
    finally:
        run(
            "shell",
            "rm -f " + stage + "/quiet.py " + stage + "/env.dump; rmdir " + stage,
        )


if __name__ == "__main__":
    try:
        device(*sys.argv[1:])
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError):
        sys.exit("standalone: Could not verify boot settings. Keep power connected.")
