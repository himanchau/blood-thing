"""Runs on the paired device from a private, verified staging directory."""

import fcntl
import hashlib
import os
import signal
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

BASE = Path("/var/blood-thing")
CONF = Path("/etc/supervisor.d/blood-thing-native.conf")
WESTON = Path("/etc/aml-weston.ini")
ART = BASE / "startup.png"
LOGO = Path("/dev/logo")
VENDOR = "77a3d5d9aaf11261e30523d50b203dadacf3e24846b766f6c94d5b7b42f7f3c3"
WESTON_SHA = "5ffb0848029d49efb1e214f8a51dafd35a151610540771468eb3f94a68add8af"
OLD = b"background-image=/usr/share/qt-superbird-app/webapp/images/appstart.png"
NEW = b"background-image=/var/blood-thing/startup.png"
PROGRAMS = ("chromium", "superbird", "swupdate")
OVERRIDE = "".join(f"[program:{n}]\nautostart=false\n" for n in PROGRAMS).encode()
BMP = 768404
START = BMP + 138
END = START + 480 * 800 * 2
CRC = 152


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def logo(original, pixels):
    require(digest(original) == VENDOR, "Unexpected logo partition")
    require(len(pixels) == END - START, "Expected portrait RGB565")
    image = bytearray(original)
    image[START:END] = pixels
    struct.pack_into("<I", image, CRC, zlib.crc32(image[BMP:END]))
    return bytes(image)


def replace(path, data, mode=0o644):
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
        os.fchmod(f.fileno(), mode)
        f.flush()
        os.fsync(f.fileno())
    try:
        require(tmp.read_bytes() == data, "Staging error")
        os.replace(str(tmp), str(path))
    finally:
        if tmp.exists():
            tmp.unlink()


def write_logo(fd, image):
    for a, b in ((START, END), (CRC, CRC + 4)):
        require(os.pwrite(fd, image[a:b], a) == b - a, "Short logo write")
    os.fsync(fd)
    require(os.pread(fd, len(image), 0) == image, "Logo readback failed")


def readonly():
    return any(line.startswith("/dev/root / ext4 ro,") for line in open("/proc/mounts"))


def check_supervisor(enable, preview=False):
    from supervisor.options import ServerOptions

    source = Path("/etc/supervisord.conf")
    require(
        digest(source.read_bytes())
        == "576b44345b7935a2e73b4ecad0d9a91b708c045260b3e23fcc136f6321f6e075",
        "Unexpected Supervisor configuration",
    )
    if preview:
        extra = Path.cwd() / "preview.conf"
        extra.write_bytes(OVERRIDE)
        paths = [p for p in CONF.parent.glob("*.conf") if p != CONF]
        if enable:
            paths.append(extra)
        text = source.read_text().replace(
            "/etc/supervisor.d/*.conf", " ".join(map(str, paths))
        )
        source = Path.cwd() / "check.conf"
        source.write_text(text)
    opts = ServerOptions()
    opts.realize(["-c", str(source)])
    flags = {g.name: g.process_configs[0].autostart for g in opts.process_group_configs}
    require(
        all(flags.get(k) == (not enable) for k in PROGRAMS)
        and all(
            flags.get(k) for k in ("blood-thing", "bluetoothd", "backlight", "earlyoom")
        ),
        "Unexpected service plan",
    )


USB = Path("/etc/init.d/S49usbgadget")
USB_SHA = "d172f787cb5e72618d83b911985ecb13e53b7529f5cee61a58958cae32cdb142"
USB_SLEEP = b"sleep 3s # Give adbd some time to exist\n"
USB_WAIT = b"""# blood-thing: ep0 exists before adbd has registered its descriptors.
# Wait for both data endpoints and a controller. Bound the slow path.
bt_wait=0
while [ "$bt_wait" -lt 60 ]; do
    if [ -e /dev/usb-ffs/adb/ep1 ] && [ -e /dev/usb-ffs/adb/ep2 ]; then
        for bt_udc in /sys/class/udc/*; do
            if [ -e "$bt_udc" ]; then break 2; fi
        done
    fi
    sleep 0.05
    bt_wait=$((bt_wait + 1))
done
unset bt_wait bt_udc
"""


def usb_images(current):
    original = current.replace(USB_WAIT, USB_SLEEP)
    require(
        digest(original) == USB_SHA and original.count(USB_SLEEP) == 1,
        "Unsupported USB startup script. No change made.",
    )
    return original, original.replace(USB_SLEEP, USB_WAIT)


def usb_change(enable, dry):
    require(readonly() and os.getuid() == 0, "Expected a read-only system")
    if not enable:
        require(not HOOK.exists(), "Disable early startup before restoring USB startup")
    require(USB.is_file() and not USB.is_symlink(), "Unexpected USB script")
    current = USB.read_bytes()
    original, fast = usb_images(current)
    desired = fast if enable else original
    if enable:
        require(CONF.read_bytes() == OVERRIDE, "Enable native desktop first")
    # Parse locally on the unit. Never execute the script or restart USB.
    subprocess.run(["/bin/sh", "-n"], input=desired, check=True)
    backup = BASE / "vendor-usbgadget.sh"
    require(not backup.is_symlink(), "Unexpected USB backup")
    if backup.exists():
        require(backup.read_bytes() == original, "USB backup mismatch")
    if dry:
        print("CHECKED")
        return
    if current != desired:
        if not backup.exists():
            replace(backup, original, 0o600)
        require(backup.read_bytes() == original, "USB backup failed")
        mode = USB.stat().st_mode & 0o777
        os.sync()
        try:
            subprocess.check_call(["mount", "-o", "remount,rw", "/dev/root", "/"])
            require(USB.read_bytes() == current, "USB script changed during setup")
            try:
                replace(USB, desired, 0o755 if enable else 0o777)
                require(USB.read_bytes() == desired, "USB script readback failed")
                subprocess.check_call(["/bin/sh", "-n", str(USB)])
            except BaseException:
                replace(USB, current, mode)
                raise
        finally:
            restore_readonly()
    require(readonly() and USB.read_bytes() == desired, "USB verification failed")
    print("COMMITTED")


# The early hook only runs the native shell. Keep the existing S51 launch
# as a fallback if graphics are unavailable before udev finishes.
HOOK = Path("/etc/init.d/S09shift")
COMPOSITOR = Path("/etc/init.d/S51Weston")
COMPOSITOR_SHA = "e679c0b71bc1220ed3eb6c58bddb6c850ee5706b05cc8786ba9a670c4c537341"
EGL_CONFIG = Path("/etc/meson_egl.conf")
WESTON_LINE = b'         echo "Starting weston..."'
LEGACY_GUARD = b"""         # Shift may have started Weston while udev was settling.
         if [ -e /run/shift-weston ] && pidof weston >/dev/null; then
             exit 0
         fi
"""
# Launch Weston only for older releases, compatibility installs or recovery.
GUARD = LEGACY_GUARD + b"""         # DASH_KMS_GUARD
         if [ -f /etc/supervisor.d/blood-thing-native.conf ] &&
            [ -f /etc/supervisor.d/blood-thing.conf ] &&
            [ -x /var/blood-thing/current/blood-thing ] &&
            [ ! -e /run/dash-wayland ] &&
            grep -q '^DASH_KMS=1$' /var/blood-thing/current/standalone-service.sh; then
             exit 0
         fi
"""
EARLY = b"""#!/bin/sh
# Nonblocking, opt-in early display for Shift. rcS must always continue.
[ "$1" = start ] || exit 0
[ -f /etc/supervisor.d/blood-thing-native.conf ] || exit 0
[ -f /etc/supervisor.d/blood-thing.conf ] || exit 0
app=/var/blood-thing/current/standalone-service.sh
[ -f "$app" ] && grep -q '^    export SHIFT_EARLY=1$' "$app" || exit 0
[ -c /dev/mali0 ] && [ -c /dev/dri/card0 ] || exit 0
[ ! -e /run/shift-early.pid ] || exit 0
umask 077
setsid /bin/sh "$app" early </dev/null >>/run/shift-early.log 2>&1 &
(
    # The DRM and GPU device nodes already exist. Overlap Weston startup
    # with udev enumeration. S51 still runs if this launch exits early.
    i=0
    while [ ! -S /run/udev/control ]; do
        [ "$i" -lt 60 ] || exit 0
        usleep 5000
        i=$((i + 1))
    done
    [ ! -e /run/openvt.pid ] || exit 0
    [ ! -S /run/wayland/wayland-0 ] || exit 0
    read -r t rest < /proc/uptime
    echo "WESTON_START $t"
    : > /run/shift-weston
    umask 022
    /etc/init.d/S51Weston start
) </dev/null >>/run/shift-early.log 2>&1 &
exit 0
"""


def early_images(current):
    original = current.replace(GUARD, b"").replace(LEGACY_GUARD, b"")
    require(
        digest(original) == COMPOSITOR_SHA and original.count(WESTON_LINE) == 1,
        "Unsupported Weston init script",
    )
    fast = original.replace(WESTON_LINE, GUARD + WESTON_LINE)
    legacy = original.replace(WESTON_LINE, LEGACY_GUARD + WESTON_LINE)
    require(current in (original, legacy, fast), "Unexpected Weston guard")
    return original, fast


def early_change(action, dry):
    require(readonly() and os.getuid() == 0, "Expected a read-only system")
    require(
        COMPOSITOR.is_file() and not COMPOSITOR.is_symlink(), "Unexpected Weston script"
    )
    require(
        not HOOK.is_symlink() and (not HOOK.exists() or HOOK.is_file()),
        "Unexpected early hook",
    )
    current = COMPOSITOR.read_bytes()
    original, fast = early_images(current)
    hook = HOOK.read_bytes() if HOOK.exists() else None
    require(hook in (None, EARLY), "Unrecognized early startup hook")
    if action == "early-status":
        print(
            "EARLY"
            if hook and current != original
            else "ORIGINAL"
            if not hook and current == original
            else "PARTIAL"
        )
        return
    enable = action == "early-enable"
    desired = fast if enable else original
    if enable:
        require(CONF.read_bytes() == OVERRIDE, "Enable native desktop first")
        require(
            b"export SHIFT_EARLY=1"
            in (BASE / "current/standalone-service.sh").read_bytes(),
            "Update standalone startup first",
        )
        require(
            EGL_CONFIG.read_bytes().strip() == b"wayland_drm",
            "Expected Thing Labs DRM display",
        )
        usb = USB.read_bytes()
        require(usb == usb_images(usb)[1], "Enable the faster USB startup first")
    backup = BASE / "vendor-S51Weston"
    require(not backup.is_symlink(), "Unexpected Weston backup")
    if backup.exists():
        require(backup.read_bytes() == original, "Weston backup mismatch")
    for data in (EARLY, desired):
        subprocess.run(["/bin/sh", "-n"], input=data, check=True)
    if dry:
        print("CHECKED")
        return
    if current != desired or bool(hook) != enable:
        if not backup.exists():
            replace(backup, original, 0o600)
        require(backup.read_bytes() == original, "Weston backup failed")
        os.sync()
        try:
            subprocess.check_call(["mount", "-o", "remount,rw", "/dev/root", "/"])
            require(
                COMPOSITOR.read_bytes() == current
                and not HOOK.is_symlink()
                and (HOOK.read_bytes() if HOOK.exists() else None) == hook,
                "Boot scripts changed since verification",
            )
            try:
                # The duplicate guard must exist whenever the hook can run.
                # If interrupted between renames the guard alone is inert.
                if not enable and hook:
                    HOOK.unlink()
                    os.sync()
                replace(COMPOSITOR, desired, 0o755)
                require(COMPOSITOR.read_bytes() == desired, "Weston readback failed")
                os.sync()
                if enable and hook != EARLY:
                    replace(HOOK, EARLY, 0o755)
                    require(HOOK.read_bytes() == EARLY, "Early hook readback failed")
            except BaseException:
                if not hook and HOOK.exists():
                    HOOK.unlink()
                replace(COMPOSITOR, current, 0o755)
                if hook:
                    replace(HOOK, hook, 0o755)
                raise
        finally:
            restore_readonly()
    require(
        readonly()
        and COMPOSITOR.read_bytes() == desired
        and (HOOK.read_bytes() == EARLY if enable else not HOOK.exists()),
        "Early startup verification failed",
    )
    print("COMMITTED")


def restore_readonly():
    os.sync()
    for _ in range(2):
        if readonly():
            break
        subprocess.call(["mount", "-o", "remount,ro", "/dev/root", "/"])
    require(readonly(), "CRITICAL system failed to return to read-only")


def change(enable, dry):
    require(readonly() and os.getuid() == 0, "Expected a read-only system")
    require(not CONF.is_symlink() and not WESTON.is_symlink(), "Unsafe configuration")
    if not enable:
        require(not HOOK.exists(), "Disable early startup before restoring the desktop")
    existing = CONF.read_bytes() if CONF.exists() else None
    require(existing in (None, OVERRIDE), "Unknown startup override")
    current = WESTON.read_bytes()
    original = current.replace(NEW, OLD)
    require(
        digest(original) == WESTON_SHA and OLD in original,
        "Unexpected Weston configuration",
    )
    desired = original.replace(OLD, NEW) if enable else original
    if enable:
        require(
            b"BLOOD_THING_NATIVE"
            in (BASE / "current/standalone-service.sh").read_bytes(),
            "Update the standalone app first",
        )
    check_supervisor(enable, True)
    require(
        LOGO.is_block_device()
        and Path("/sys/dev/block/179:7/size").read_text().strip() == "16384"
        and LOGO.stat().st_rdev == os.makedev(179, 7),
        "Unexpected logo device",
    )
    before = LOGO.read_bytes()
    backup = BASE / "vendor-logo.dump"
    require(not backup.is_symlink(), "Unsafe backup path")
    baseline = backup.read_bytes() if backup.exists() else before
    require(digest(baseline) == VENDOR, "Original startup graphics unavailable")
    require(before == logo(baseline, before[START:END]), "Unrecognized logo structure")
    if enable:
        pixels = Path("panel.bin").read_bytes()
        after = logo(baseline, pixels)
    else:
        after = baseline
    if dry:
        print("CHECKED")
        return
    if not backup.exists():
        replace(backup, baseline, 0o600)
    require(backup.read_bytes() == baseline, "Logo backup failed")
    if enable:
        replace(ART, Path("startup.png").read_bytes())
    os.sync()
    if current != desired or bool(existing) != enable:
        try:
            subprocess.check_call(["mount", "-o", "remount,rw", "/dev/root", "/"])
            try:
                if current != desired:
                    replace(WESTON, desired)
                if enable and not existing:
                    replace(CONF, OVERRIDE)
                elif not enable and existing:
                    CONF.unlink()
                require(WESTON.read_bytes() == desired, "Background mismatch")
                check_supervisor(enable)
            except BaseException:
                replace(WESTON, current)
                if existing:
                    replace(CONF, existing)
                elif CONF.exists():
                    CONF.unlink()
                raise
        finally:
            restore_readonly()
    check_supervisor(enable)
    if before != after:
        with LOGO.open("r+b", buffering=0) as fd:
            require(
                os.pread(fd.fileno(), len(before), 0) == before,
                "Logo changed during setup",
            )
            try:
                write_logo(fd.fileno(), after)
            except BaseException:
                write_logo(fd.fileno(), before)
                raise
    require(
        LOGO.read_bytes() == after and readonly(), "Final startup verification failed"
    )
    print("COMMITTED")


if __name__ == "__main__":
    try:
        action, step = sys.argv[1:]
        require(
            action
            in (
                "enable",
                "disable",
                "usb-enable",
                "usb-disable",
                "usb-status",
                "early-enable",
                "early-disable",
                "early-status",
            ),
            "Unknown desktop action",
        )
        require(step in ("check", "apply"), "Unknown desktop step")
        with open("/run/blood-thing-desktop.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            for sig in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, signal.SIG_IGN)
            if action.startswith("early-"):
                early_change(action, step == "check")
            elif action == "usb-status":
                current = USB.read_bytes()
                original, fast = usb_images(current)
                print("FAST" if current == fast else "ORIGINAL")
            elif action.startswith("usb-"):
                usb_change(action == "usb-enable", step == "check")
            else:
                change(action == "enable", step == "check")
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        print("standalone: " + str(exc))
        sys.exit(1)
