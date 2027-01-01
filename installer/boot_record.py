"""Explicitly acknowledge a healthy Dash boot on Thing Labs 8.9.2 USB slot A."""

import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import zlib

SIZE = 8 * 1024 * 1024
OFFSET = 2048
# The published image's CRC is stale. Use its raw bytes exclusively as a
# fingerprint for the rest of the partition. Live CRCs must verify independently.
RELEASE = bytes.fromhex(
    "00414230010000000f0700000e070100000000000000000000000000e4572261"
)
DIGEST = "33560e0e1333bbb4f3ddc3a23cccb4efbb1eb290497984d36c8fed9ad0e38707"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def slots(record):
    require(
        len(record) == 32
        and record[:8] == RELEASE[:8]
        and record[11] == 0
        and record[15:28] == RELEASE[15:28]
        and zlib.crc32(record[:28]) == int.from_bytes(record[28:], "big"),
        "Unknown A/B layout or invalid CRC",
    )
    return record[8:11], record[12:15]


def replace_record(image, record):
    return image[:OFFSET] + record + image[OFFSET + 32 :]


def confirmed(image):
    require(
        len(image) == SIZE and sha(replace_record(image, RELEASE)) == DIGEST,
        "Unexpected misc partition contents",
    )
    record = image[OFFSET : OFFSET + 32]
    a, b = slots(record)
    require(b == bytes([14, 7, 1]), "Expected untouched slot B")
    if a == bytes([15, 7, 1]):
        return image
    require(
        a[0] == 15 and 1 <= a[1] <= 6 and a[2] == 0,
        "Expected slot A with remaining tries",
    )
    body = record[:9] + bytes([7, 1]) + record[11:28]
    return replace_record(image, body + zlib.crc32(body).to_bytes(4, "big"))


def running_a(args):
    return [x for x in args if x.startswith("root=")] == ["root=/dev/mmcblk0p14"] and [
        x for x in args if x.startswith("androidboot.slot_suffix=")
    ] == ["androidboot.slot_suffix=_a"]


def check_dash():
    require(
        running_a(Path("/proc/cmdline").read_text().split())
        and "SHORT_VERSION v8.9.2-release"
        in Path("/etc/superbird/version").read_text(),
        "Expected Thing Labs 8.9.2 running slot A",
    )
    service = Path("/run/blood-thing-service.pid").read_text().strip()
    status = subprocess.check_output(
        ["supervisorctl", "status", "blood-thing"], timeout=8
    ).decode()
    require(
        service.isdigit()
        and re.match(r"blood-thing\s+RUNNING\s+pid " + service + ",", status),
        "Dash Supervisor service is not running",
    )
    binary = Path("/var/blood-thing/current/blood-thing").resolve(strict=True)
    displays = []
    for pid in subprocess.check_output(["pidof", "blood-thing"]).decode().split():
        if not pid.isdigit():
            continue
        proc = Path("/proc") / pid
        try:
            if os.readlink(proc / "exe") != str(binary) or (
                proc / "cmdline"
            ).read_bytes().split(b"\0")[1:] != [b"--standalone", b""]:
                continue
            info = (proc / "stat").read_text().split()
            if info[2] not in ("R", "S"):
                continue
            log = Path("/run/blood-thing.log")
            if info[3] != service:
                if not Path("/run/shift-managed").is_file() or Path(
                    "/run/shift-early.pid"
                ).read_text().split() != [pid, info[21]]:
                    continue
                log = Path("/run/shift-early.log")
            inputs = set()
            for fd in (proc / "fd").iterdir():
                try:
                    path = os.readlink(fd)
                except FileNotFoundError:
                    continue
                if re.fullmatch(r"/dev/input/event\d+", path):
                    inputs.add(path)
            if len(inputs) == 3:
                displays.append((log, int(info[21])))
        except (FileNotFoundError, ProcessLookupError):
            continue
    require(
        len(displays) == 1, "Expected one supervised Dash display with three inputs"
    )
    log, ticks = displays[0]
    swaps = re.findall(r"^FIRST_SWAP\s+([0-9.]+)\s+grid$", log.read_text(), re.M)
    require(
        swaps and float(swaps[-1]) >= ticks / os.sysconf("SC_CLK_TCK"),
        "Current Dash grid has not appeared",
    )


def write_verified(fd, before, after):
    def write(image):
        require(
            os.pwrite(fd, image[OFFSET : OFFSET + 32], OFFSET) == 32,
            "Short boot record write",
        )
        os.fsync(fd)
        require(os.pread(fd, SIZE, 0) == image, "Boot record readback failed")

    require(os.pread(fd, SIZE, 0) == before, "Boot record changed before update")
    try:
        write(after)
    except (OSError, RuntimeError):
        # Restore just the original record, then verify the whole partition.
        write(before)
        raise


def device(action, expected=None):
    import fcntl
    import signal

    # Only the separately authorized, hash-pinned startup hook uses healthy.
    healthy = action == "healthy" and expected is None
    require(
        healthy or (action in ("backup", "confirm") and expected),
        "Unknown boot record operation",
    )
    flags = os.O_RDONLY if action == "backup" else os.O_RDWR
    with open("/run/blood-thing-desktop.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fd = os.open("/dev/misc", flags | os.O_NOFOLLOW)
        try:
            dev = os.fstat(fd)
            require(
                stat.S_ISBLK(dev.st_mode)
                and dev.st_rdev == os.makedev(179, 16)
                and Path("/sys/dev/block/179:16/size").read_text().strip() == "16384",
                "Unexpected misc layout",
            )
            before = os.pread(fd, SIZE, 0)
            require(
                healthy or sha(before) == expected,
                "Boot record changed since inspection",
            )
            after = confirmed(before)
            check_dash()
            if action == "backup":
                with open("misc.dump", "xb") as f:
                    f.write(before)
                print(sha(before))
                return
            if before != after:
                for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                    signal.signal(sig, signal.SIG_IGN)
                write_verified(fd, before, after)
            print(sha(after))
        finally:
            os.close(fd)


# A status check must not stage code, make backups or create locks on the device.
STATUS = """python3 -IB -c '
import hashlib, os, stat
with open("/dev/misc", "rb", opener=lambda p,f: os.open(p, f | os.O_NOFOLLOW)) as src:
    dev = os.fstat(src.fileno())
    if not stat.S_ISBLK(dev.st_mode) or dev.st_rdev != os.makedev(179,16):
        raise SystemExit(1)
    data = src.read(8388609)
    if len(data) != 8388608:
        raise SystemExit(1)
print(data[2048:2080].hex(), hashlib.sha256(data).hexdigest())
print(*(x for x in open("/proc/cmdline").read().split() if x.startswith(("root=", "androidboot.slot_suffix="))))
'"""


def configure(adb, serial, setting, root, ask):
    if __package__:
        from . import standalone as api
    else:
        import standalone as api

    require(setting in ("status", "confirm"), "Unknown boot record operation")

    def run(*args):
        return api.adb_command(adb, serial, *args)

    record, digest, *args = run("shell", STATUS).split()
    require(re.fullmatch("[a-f0-9]{64}", digest), "Missing misc digest")
    a, b = slots(bytes.fromhex(record))
    for slot, (priority, tries, success) in (("A", a), ("B", b)):
        print(
            slot, "· priority", priority, "· remaining", tries, "· confirmed", success
        )
    if setting == "status":
        return False
    require(running_a(args), "Only a healthy boot from slot A can be confirmed")
    stage = run("shell", "umask 077; mktemp -d /var/blood-stage-XXXXXX")
    require(api.STAGE.fullmatch(stage), "Invalid staging directory")
    try:
        source = Path(__file__)
        run("push", str(source), stage + "/boot_record.py")
        cmd = (
            "cd "
            + stage
            + " && test \"$(sha256sum boot_record.py | cut -d' ' -f1)\" = "
            + sha(source.read_bytes())
            + " && umask 077 && python3 -IB boot_record.py "
        )
        require(run("shell", cmd + "backup " + digest) == digest, "Boot backup failed")
        require(not root.is_symlink(), "Unexpected backup path")
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix="boot-record-", dir=str(root)))
        target = folder / "misc.dump"
        run("pull", stage + "/misc.dump", str(target))
        target.chmod(0o600)
        with target.open("rb+") as f:
            os.fsync(f.fileno())
        before = target.read_bytes()
        require(
            sha(before) == digest and before[OFFSET : OFFSET + 32].hex() == record,
            "Boot record backup mismatch",
        )
        after = confirmed(before)
        with (folder / "SHA256SUMS").open("x") as f:
            f.write(digest + "  misc.dump\n")
            f.flush()
            os.fsync(f.fileno())
        print("Verified private misc backup in", folder)
        print(
            "This confirms slot A and installs a health check for future Dash boots."
        )
        print(
            "After each successful startup it confirms slot A again. A failed write could require USB recovery."
        )
        if (
            ask("Keep USB power connected. Type CONFIRM to mark slot A successful.")
            != "CONFIRM"
        ):
            print("Cancelled.")
            return False
        try:
            require(
                run("shell", cmd + "confirm " + digest) == sha(after), "Readback failed"
            )
        except (Exception, KeyboardInterrupt) as exc:
            raise RuntimeError(
                "Do not reboot. Keep USB connected and check the misc backup."
            ) from exc
        print("Verified slot A confirmation. Slot B and all other data are unchanged.")
        return True
    finally:
        run(
            "shell",
            "rm -f "
            + stage
            + "/boot_record.py "
            + stage
            + "/misc.dump; rmdir "
            + stage,
        )


if __name__ == "__main__":
    try:
        device(*sys.argv[1:])
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit("standalone: Boot record verification failed. " + str(exc))
