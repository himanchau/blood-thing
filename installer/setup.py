"""Guided installer. Firmware writes are always interactive, including recovery."""

import argparse
import json
import os
import re
import secrets
import shutil
import ssl
import subprocess as sp
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

if sys.version_info < (3, 11):  # noqa: UP036 - detect old host interpreters
    sys.exit("Install Python 3.11 or newer from https://www.python.org/downloads/")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import boot_record
import desktop
import quiet
import standalone
import wireless
from runtime import LOCAL, ROOT, WIN, available, install_tool

TOOLS = LOCAL / "installer"
PY = TOOLS / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")
TOOL = TOOLS / "superbird-tool/superbird_tool.py"
ARCHIVE = TOOLS / "thinglabs.zip"
PAIRED = LOCAL / "paired-device"
BACKUPS = Path.home() / "blood-thing-backups"
SERIAL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}")
INSTALL = "Install.cmd" if WIN else "./install"


def ask(message):
    if not sys.stdin.isatty():
        raise RuntimeError("Open the installer in a terminal to make this choice.")
    return input(message + " ").strip()


def yes(message):
    return ask(message + " [y/N]").lower() in ("y", "yes")


def run(*args, capture=False, timeout=None, env=None):
    result = sp.run(
        [str(a) for a in args],
        cwd=ROOT,
        env=env,
        check=True,
        stdout=sp.PIPE if capture else None,
        stderr=sp.PIPE if capture else None,
        text=True,
        timeout=timeout,
    )
    return result.stdout.strip() if capture else None


def provision(command):
    return run(
        sys.executable,
        "-I",
        "-B",
        "installer/provision.py",
        command,
        capture=command == "detect",
    )


def firmware(action, root, archive=None):
    args = [
        sys.executable if action == "verify" else PY,
        "-I",
        "-B",
        "installer/firmware.py",
        action,
        "--backup",
        root,
    ]
    if action != "verify":
        args.extend(["--tool", TOOL])
    if archive:
        args.extend(["--archive", archive])
    run(*args)


def paired():
    if not PAIRED.exists():
        return None
    value = PAIRED.read_text().strip()
    if not SERIAL.fullmatch(value):
        raise RuntimeError(
            "Invalid local pairing. Move .local/paired-device aside and retry."
        )
    return value


def find(adb):
    rows = run(adb, "devices", "-l", capture=True, timeout=15).splitlines()
    found = []
    for row in rows:
        parts = row.split()
        if len(parts) < 2 or row.startswith("List of devices"):
            continue
        if not SERIAL.fullmatch(parts[0]) or parts[1] != "device":
            if len(parts) >= 2 and parts[1] in ("unauthorized", "offline", "no"):
                raise RuntimeError(
                    "An ADB device is offline or unauthorized. Disconnect unrelated devices and retry."
                )
            continue
        if not re.search(
            r"\b(?:product:spotify-car-thing|model:Car_Thing|device:superbird)\b",
            row,
            re.IGNORECASE,
        ):
            continue
        # Ignore network transports. Windows ADB does not always report usb:.
        if not WIN and "usb:" not in row:
            continue
        found.append(parts[0])
    if len(found) > 1:
        raise RuntimeError(
            "Multiple Car Things found. Leave only the intended unit connected."
        )
    if not found:
        return None
    serial = found[0]
    info = run(
        adb,
        "-s",
        serial,
        "shell",
        "cat /etc/superbird/version; id -u; test -f /usr/share/qt-superbird-app/webapp/index.html && test -x /usr/bin/supervisorctl && echo screen-ready",
        capture=True,
        timeout=12,
    )
    if not (
        "SHORT_VERSION v8.9.2-release" in info
        and "0" in info.splitlines()
        and "screen-ready" in info.splitlines()
    ):
        raise RuntimeError(
            "Unsupported ADB device or firmware. Expected authorized Thing Labs 8.9.2."
        )
    return serial


def verify_runtime():
    # Fail before any device or network operation if the portable release is damaged.
    sys.path.insert(0, str(ROOT))
    try:
        from bridge.session import pack_catalog
    finally:
        sys.path.pop(0)
    bundle = standalone.check_bundle(include_apps=True)
    try:
        catalog = pack_catalog(
            json.loads(bundle["apps.json"]),
            json.loads((ROOT / "blood-thing.json").read_bytes()),
        )
        return len(catalog.ids)
    except (KeyError, ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError(
            "Check the app catalog and blood-thing.json settings."
        ) from exc


def runtime():
    verify_runtime()
    path = available()
    if not path:
        print("Review Google's SDK terms at https://developer.android.com/studio/terms")
        if not yes(
            "Accept those terms and download Android Platform Tools 37.0.3 locally?"
        ):
            raise RuntimeError("Install adb yourself and reopen the installer.")
        install_tool()
        path = available()
        if not path:
            raise RuntimeError("Cannot run adb. See docs/install.md.")
    return path


def supports_bluetooth():
    return getattr(ssl, "HAS_PSK", False) and hasattr(
        ssl.SSLContext, "set_psk_client_callback"
    )


BLUETOOTH_HELP = (
    "Bluetooth requires Python 3.13+ with OpenSSL PSK support. USB is still available."
)


def choose_backup():
    old = LOCAL / "firmware/backup-path"
    choices = sorted((p.parent for p in BACKUPS.glob("*/SHA256SUMS")), reverse=True)
    if old.is_file():
        original = Path(old.read_text().strip())
        if original.is_dir() and original not in choices:
            choices.append(original)
    for i, p in enumerate(choices):
        print(f"  {i + 1}. {p}")
    value = ask("Choose a backup number or enter the path to its folder.")
    if value.isdecimal() and 1 <= int(value) <= len(choices):
        return choices[int(value) - 1]
    if not value or not Path(value).expanduser().is_dir():
        raise RuntimeError("No backup selected.")
    return Path(value).expanduser().resolve()


def prepare():
    print("Disconnect other Amlogic devices. Hold presets 1 and 4 while plugging in")
    print(
        "the Car Thing with a USB data cable. Release both when the screen stays black."
    )
    while True:
        ask("Press Return when ready, or Ctrl+C to cancel.")
        state = provision("detect")
        if state == "absent":
            print("No device found. Try a different data cable or USB port.")
            continue
        if state not in ("bootrom", "burn"):
            raise RuntimeError(
                "Cannot identify one supported USB boot device. Check USB permissions and drivers."
            )
        if not yes(
            "Confirm this is your Spotify Car Thing and the only USB boot device connected. Continue?"
        ):
            raise RuntimeError("Cancelled before preparing the device.")
        if state == "bootrom":
            provision("prepare")
        if provision("detect") != "burn":
            raise RuntimeError("Device did not enter USB burn mode.")
        return


@contextmanager
def exclusive():
    # The OS releases the lock even if the wizard is interrupted.
    lock = Path.home() / ".blood-thing"
    lock.mkdir(mode=0o700, exist_ok=True)
    with (lock / "firmware.lock").open("a+b") as f:
        try:
            if WIN:
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            raise RuntimeError(
                "Another firmware session is running. Finish it first."
            ) from e
        yield


def maintenance(action, root=None, archive=None):
    fresh = action in ("setup", "backup")
    installing = action in ("setup", "flash")
    if fresh:
        root = root or BACKUPS / (
            datetime.now().strftime("original-%Y%m%d-%H%M%S-") + secrets.token_hex(3)
        )
        if root.exists() or root.is_symlink():
            raise RuntimeError(
                "Choose a new backup directory. Existing files will never be replaced."
            )
        root.parent.mkdir(exist_ok=True, parents=True, mode=0o700)
        if shutil.disk_usage(root.parent).free < 6 * 1024**3:
            raise RuntimeError("Allow at least 6 GiB free at the backup location.")
    else:
        root = root or choose_backup()
        firmware("verify", root)
    print("Private recovery folder ·", root)
    if installing or action == "restore":
        tmp = Path(tempfile.gettempdir())
        shared = fresh and tmp.stat().st_dev == root.parent.stat().st_dev
        space = 10 if shared else 6
        if shutil.disk_usage(tmp).free < space * 1024**3:
            raise RuntimeError(
                f"Allow at least {space} GiB free on the temporary volume."
            )
    if not shutil.which("git"):
        raise RuntimeError("Install Git and libusb first. See docs/requirements.md.")
    print("Keep this computer awake and connected to power during transfers.")
    print(
        "Use a private backup location. The copy includes settings and personal data."
    )
    if not yes("Set up or verify the pinned USB tools in this folder?"):
        return False
    provision("setup")
    if installing and not archive:
        print(
            "Downloading or checking Thing Labs 8.9.2 USB only (307 MB)…",
            flush=True,
        )
        provision("download")
        archive = ARCHIVE
    provision("verify")
    prepare()
    if fresh:
        print(
            "Reading the 16 partitions twice. This can take several minutes.",
            flush=True,
        )
        firmware("backup", root)
        print("Keep a private copy of this folder on a second drive.", root)
    if installing or action == "restore":
        try:
            print("Verifying the recovery copy and any selected release…", flush=True)
            firmware("verify", root, archive)
            provision("verify")
            firmware("flash" if installing else "restore", root, archive)
        except (Exception, KeyboardInterrupt):
            print(
                "Stopped. If a write began, do not try to boot normally. Keep the backup."
            )
            print(
                f'After reviewing the error see docs/firmware.md and use {INSTALL} restore --backup "{root}"'
            )
            raise
    print("Finished. Reconnect normally without holding buttons.")
    return True


def auto(adb, action, serial):
    run(
        sys.executable,
        "-I",
        "-B",
        "installer/autoboot.py",
        action,
        serial,
        env={**os.environ, "ADB": adb, "BLOOD_THING_BUNDLE": "1"},
    )


def boot_setup(adb, serial, setting):
    if not serial or serial != paired():
        raise RuntimeError("Connect the paired display over USB.")

    def shell(command):
        return standalone.adb_command(adb, serial, "shell", command)

    base = "/var/blood-thing"
    marker = base + "/confirm-boot"
    if setting == "status":
        boot_record.configure(adb, serial, setting, BACKUPS, ask)
        print(
            shell(
                f"test -f {marker} && echo 'Boot checks enabled' || echo 'Boot checks off'"
            )
        )
        return
    if setting == "disable":
        if ask("Type DISABLE to stop confirming healthy Dash boots.") == "DISABLE":
            if (
                shell(f"rm -f {marker} && sync && test ! -e {marker} && echo DISABLED")
                != "DISABLED"
            ):
                raise RuntimeError("Could not disable boot checks")
            print("Boot checks off. Unconfirmed boots can switch the active system.")
        return
    wanted = standalone.sha(standalone.script(standalone.SERVICE))
    if (
        not standalone.status(adb, serial)["running"]
        or shell(f"sha256sum {base}/current/standalone-service.sh | cut -c1-64")
        != wanted
    ):
        raise RuntimeError(
            "Install the current standalone release and boot Dash before confirming."
        )
    if boot_record.configure(adb, serial, setting, BACKUPS, ask):
        if (
            shell(
                f"cd {base} && umask 077 && tmp=$(mktemp .confirm-XXXXXX) && "
                f'printf shift-v1 > "$tmp" && mv -fT "$tmp" confirm-boot && sync && '
                'test "$(cat confirm-boot)" = shift-v1 && echo ENABLED'
            )
            != "ENABLED"
        ):
            raise RuntimeError(
                "Slot confirmed once. Future checks could not be enabled."
            )
        print("Healthy Dash boots will now confirm automatically.")


def early_setup(adb, serial, setting):
    if not serial or serial != paired():
        raise RuntimeError("Connect your paired Car Thing over USB.")
    action = "early-" + setting
    if setting == "status":
        print("Early startup", desktop.configure(adb, serial, action, check=True))
        return
    desktop.configure(adb, serial, action, check=True)
    print("This briefly makes the system writable to change Dash and Weston startup.")
    print("A failed write could affect startup. Keep power connected.")
    if ask("Type EARLY to continue.") != "EARLY":
        print("Cancelled.")
        return
    desktop.configure(adb, serial, action)
    print("Early startup verified. Power cycle to apply.")


def usb_setup(adb, serial, setting):
    if not serial or serial != paired():
        raise RuntimeError("Connect your paired Car Thing over USB.")
    action = "usb-" + setting
    if setting == "status":
        print("USB startup", desktop.configure(adb, serial, action, check=True))
        return
    desktop.configure(adb, serial, action, check=True)
    print("This briefly makes the system writable to change the USB startup wait.")
    print("A failed write could prevent USB access. Keep power connected.")
    if ask("Type USB to continue.") != "USB":
        print("Cancelled.")
        return
    desktop.configure(adb, serial, action)
    print("USB startup verified. Power cycle to apply.")


def desktop_setup(adb, serial, setting, logo=None):
    if (
        not serial
        or serial != paired()
        or not standalone.status(adb, serial)["installed"]
    ):
        raise RuntimeError(
            "Connect your paired Car Thing with standalone startup installed."
        )
    if setting == "status":
        print(
            "Native desktop" if desktop.active(adb, serial) else "Compatibility desktop"
        )
        return
    if setting == "enable":
        if logo is None:
            print(
                "Choose a symbol from installer/marks. Preview Dash in docs/dash-device.gif."
            )
            for n, name in enumerate(desktop.MARKS, 1):
                print(n, name)
            logo = (
                ask("Number, name, or path to an 800 × 480 RGB PNG (Return for Dash)")
                or "dash"
            )
            if logo in map(str, range(1, len(desktop.MARKS) + 1)):
                logo = desktop.MARKS[int(logo) - 1]
        if logo.lower() == "shift":
            logo = "eyes"
        if logo.lower() in desktop.MARKS:
            logo = logo.lower()
        print(
            "Start the native UI without Chromium, the Spotify phone service or its updater."
        )
        print("Startup artwork:", logo)
    else:
        print(
            "Restore the previous startup images and allow the vendor services at boot."
        )
    desktop.configure(adb, serial, setting, logo, check=True)
    print(
        "This briefly makes the system writable and updates boot graphics. Power loss could affect startup."
    )
    print("Keep your original firmware backup and leave USB connected.")
    if ask("Type DESKTOP to continue.") != "DESKTOP":
        print("Cancelled.")
        return
    desktop.configure(adb, serial, setting, logo)
    print("Verified startup files and logo readback. Power cycle to apply.")


def persistent(adb, serial, action, setting):
    if not serial or serial != paired():
        raise RuntimeError("Connect the paired Car Thing with a USB cable first.")
    state = standalone.status(adb, serial)
    if setting == "status":
        print("Standalone startup", "installed" if state["installed"] else "absent")
        print("Standalone service", "running" if state["running"] else "stopped")
        print("Bluetooth key on device", "present" if state["bluetooth"] else "absent")
        print(
            "This host", "configured" if wireless.marked(serial) else "not configured"
        )
        return
    if action == "standalone" and setting in ("stop", "start"):
        if not state["installed"]:
            raise RuntimeError("Standalone startup is not installed.")
        if state["running"] != (setting == "start"):
            print(
                standalone.adb_command(
                    adb, serial, "shell", "supervisorctl " + setting + " blood-thing"
                )
            )
            if setting == "stop":
                time.sleep(3)
        return
    if (
        action == "standalone"
        and setting in ("disable", "rollback")
        and desktop.active(adb, serial)
    ):
        raise RuntimeError("Run ./install desktop disable before removal or rollback.")
    if state["running"]:
        raise RuntimeError("Run ./install standalone stop over USB and retry.")
    if action == "bluetooth":
        if not state["installed"]:
            raise RuntimeError("Enable standalone startup first.")
        if setting == "disable":
            if yes("Remove the shared key from the Car Thing and forget this pairing?"):
                wireless.disable(adb, serial)
                print("Bluetooth disabled. USB attachment remains available.")
            return
        if setting != "enable":
            raise RuntimeError("Use bluetooth enable, disable or status.")
        if not supports_bluetooth():
            raise RuntimeError(BLUETOOTH_HELP)
        if not yes(
            "Provision this computer over USB? This replaces any existing Bluetooth key."
        ):
            return
        wireless.mark(serial)
        wireless.provision(adb, serial)
        print("Bluetooth provisioned. Power cycle the Car Thing to activate it.")
        return
    if setting == "rollback":
        if yes("Switch to the previous installed app release?"):
            standalone.rollback(adb, serial)
            wireless.mark(serial)
            print("Previous version selected for the next boot.")
        return
    if setting == "disable":
        if not state["installed"]:
            print("No standalone startup file on this system partition.")
            return
        print(
            "Removal briefly remounts the system writable and removes the blood-thing startup entry."
        )
        if (
            ask(
                "Type REMOVE to uninstall standalone startup and delete the Bluetooth key."
            )
            != "REMOVE"
        ):
            return
        if state["bluetooth"]:
            wireless.disable(adb, serial)
        standalone.uninstall(adb, serial)
        wireless.MARKER.unlink(missing_ok=True)
        wireless.RADIO.unlink(missing_ok=True)
        print("Removed standalone startup. The original launcher remains installed.")
        return
    standalone.check_bundle()
    print("Install local apps and start them on wall power. Keep power connected.")
    print(
        "First install briefly mounts the active system writable to add one Supervisor file."
    )
    print("An interrupted write may affect startup. Keep your original backup.")
    if ask("Type INSTALL to proceed.") != "INSTALL":
        print("Standalone installation cancelled.")
        return
    if not state["bluetooth"] and not supports_bluetooth():
        print(BLUETOOTH_HELP)
    pair = (
        not state["bluetooth"]
        and supports_bluetooth()
        and yes(
            "Enable encrypted Bluetooth with this computer using the USB connection?"
        )
    )
    run_result = standalone.install(adb, serial)
    if not run_result["installed"]:
        raise RuntimeError("Activation could not be verified.")
    wireless.mark(serial)
    print("Standalone startup installed. Verified the system is read-only again.")
    if pair:
        wireless.provision(adb, serial)
        print("Bluetooth key verified. The bridge will prefer Bluetooth.")
    print("Changes take effect at the next power-on. No reboot was requested.")
    print(
        f"Use {INSTALL} start for the host bridge, or {INSTALL} autoboot enable for automatic host launch."
    )


def connect(adb, serial, setup):
    previous = paired()
    if previous != serial:
        if previous:
            raise RuntimeError(
                "A different device is paired. Disable auto-start and move .local/paired-device aside before pairing another."
            )
        if not yes("Trust and remember this Car Thing on this computer?"):
            return
    env = {
        **os.environ,
        "ADB": adb,
        "DASH_PYTHON": sys.executable,
        "BLOOD_THING_BUNDLE": "1",
    }
    active = False
    if setup or not previous:
        active = standalone.active_display(adb, serial)
        if active:
            print("Verified the running Dash display. Attaching without reinstalling.")
        else:
            print("Checking the GPU and app screens without taking control…")
            run(
                sys.executable,
                "-I",
                "-B",
                "scripts/native.py",
                "--check",
                serial,
                env=env,
            )
    if not previous:
        LOCAL.mkdir(mode=0o700, exist_ok=True)
        with PAIRED.open("x") as f:
            f.write(serial + "\n")
    if active:
        wireless.mark(serial)
    if (
        setup
        and not wireless.marked(serial)
        and yes("Set up standalone startup for wall power?")
    ):
        with exclusive():
            persistent(adb, serial, "standalone", "enable")
            if wireless.marked(serial) and yes(
                "Use the native desktop and choose startup artwork?"
            ):
                desktop_setup(adb, serial, "enable")
    if setup and yes("Start the companion automatically after login on this computer?"):
        auto(adb, "enable", serial)
        return
    if wireless.marked(serial):
        run(sys.executable, "-I", "-B", "scripts/native.py", serial, env=env)
        return
    running = run(
        adb,
        "-s",
        serial,
        "shell",
        "pidof blood-thing || true",
        capture=True,
        timeout=10,
    )
    if running:
        print("The native shell is already running. Hold Back for 1.5 seconds to exit.")
        return
    print(
        "Opening blood-thing. Leave this window open. Hold Back for 1.5 seconds to exit."
    )
    run(sys.executable, "-I", "-B", "scripts/native.py", serial, env=env)


def main():
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Dash · set up a Spotify Car Thing over USB",
    )
    parser.add_argument(
        "action",
        nargs="?",
        default="setup",
        choices=[
            "setup",
            "doctor",
            "deck",
            "ready",
            "panel",
            "usb",
            "start",
            "backup",
            "verify",
            "flash",
            "restore",
            "autoboot",
            "standalone",
            "desktop",
            "usb-start",
            "early-start",
            "quiet-boot",
            "boot-record",
            "bluetooth",
        ],
    )
    parser.add_argument(
        "setting",
        nargs="?",
        choices=["enable", "disable", "status", "rollback", "stop", "start", "confirm"],
    )
    parser.add_argument("--logo", help="Desktop preset name or an 800 × 480 RGB PNG")
    parser.add_argument("--backup", type=lambda p: Path(p).expanduser().resolve())
    parser.add_argument("--archive", type=lambda p: Path(p).expanduser().resolve())
    args = parser.parse_args()
    act = args.action
    if (
        act
        in (
            "autoboot",
            "standalone",
            "bluetooth",
            "desktop",
            "usb-start",
            "early-start",
            "quiet-boot",
            "boot-record",
        )
    ) != bool(args.setting):
        parser.error(
            "Use boot-record status|confirm|disable, or quiet-boot, early-start, usb-start, desktop, standalone, bluetooth or autoboot with enable, disable or status"
        )
    if args.setting in ("start", "stop", "rollback") and act != "standalone":
        parser.error("Only standalone supports start, stop and rollback")
    if act == "boot-record" and args.setting not in ("confirm", "status", "disable"):
        parser.error("Use boot-record confirm, status or disable")
    if args.setting == "confirm" and act != "boot-record":
        parser.error("Only boot-record supports confirm")
    if args.logo is not None and (act != "desktop" or args.setting != "enable"):
        parser.error("Use --logo with desktop enable")
    if args.archive and act not in ("flash", "verify", "setup"):
        parser.error("--archive is for setup, flash or verify only")
    if args.backup and act not in ("backup", "verify", "flash", "restore", "setup"):
        parser.error("--backup is for firmware operations only")
    print("\nDash  •  Car Thing USB setup\n", flush=True)
    if act in ("desktop", "usb-start", "early-start", "quiet-boot", "boot-record"):
        adb = available()
        if not adb:
            raise RuntimeError("Set ADB to Android Platform Tools.")
        with exclusive():
            if act == "boot-record":
                boot_setup(adb, find(adb), args.setting)
            elif act == "quiet-boot":
                serial = find(adb)
                if not serial or serial != paired():
                    raise RuntimeError("Connect the paired display over USB.")
                if (
                    args.setting == "enable"
                    and desktop.configure(adb, serial, "early-status", check=True)
                    != "EARLY"
                ):
                    raise RuntimeError("Enable and verify early-start first.")
                quiet.configure(adb, serial, args.setting, BACKUPS, ask)
            elif act == "early-start":
                early_setup(adb, find(adb), args.setting)
            elif act == "usb-start":
                usb_setup(adb, find(adb), args.setting)
            else:
                desktop_setup(adb, find(adb), args.setting, args.logo)
        return
    if act in ("deck", "ready", "panel", "usb"):
        import deck

        deck.start(
            None if act == "panel" else available(),
            paired() if act in ("usb", "deck") else None,
            find,
            act,
        )
        return
    if act == "doctor":
        print("Python", sys.version.split()[0], "ready")
        print("Bluetooth TLS ready" if supports_bluetooth() else BLUETOOTH_HELP)
        print(f"Portable ARM bundle verified · {verify_runtime()} apps")
        tool = available()
        print("adb", "ready" if tool else "needs setup")
        if tool:
            unit = find(tool)
            print(
                "Thing Labs 8.9.2 ready"
                if unit
                else "No supported Car Thing in normal ADB mode"
            )
            if unit and paired() and unit != paired():
                raise RuntimeError("Connected unit differs from pairing.")
        print("Pairing saved" if paired() else "No saved pairing")
        print(
            "Firmware tools staged"
            if TOOL.exists()
            else "Firmware tools installed only when needed"
        )
        return
    if act == "verify":
        firmware("verify", args.backup or choose_backup(), args.archive)
        return
    if act in ("backup", "restore"):
        with exclusive():
            maintenance(act, args.backup)
        return
    if act == "autoboot" and args.setting != "enable":
        if not paired():
            raise RuntimeError("Need a paired device.")
        auto("adb", args.setting, paired())
        return
    if act in ("standalone", "bluetooth") and args.setting in (
        "disable",
        "status",
        "rollback",
        "start",
        "stop",
    ):
        adb = available()
        if not adb:
            raise RuntimeError("Set ADB to the Android Platform Tools adb executable.")
        serial = find(adb)
        if args.setting == "status":
            persistent(adb, serial, act, args.setting)
        else:
            with exclusive():
                persistent(adb, serial, act, args.setting)
        return
    adb = runtime()
    if act == "autoboot":
        if not paired() or find(adb) != paired():
            raise RuntimeError("Connect your paired Car Thing first.")
        auto(adb, args.setting, paired())
        return
    if act == "start" and wireless.marked(paired()):
        connect(adb, paired(), False)
        return
    serial = find(adb)
    if act in ("standalone", "bluetooth"):
        with exclusive():
            persistent(adb, serial, act, args.setting)
        return
    if act == "setup" and not serial:
        print(
            "No running Thing Labs device detected. If yours already runs Thing Labs,"
        )
        print("wait for startup and choose 2. Only choose 1 for a stock unit.")
        print("1   Stock Car Thing · back up and install Thing Labs 8.9.2 USB only")
        print("2   Already running Thing Labs · retry the USB connection")
        print("3   Back up the current firmware only")
        print("4   Recover from a previous backup")
        choice = ask("Choose 1–4 or press Return to cancel.")
        if choice in ("3", "4"):
            with exclusive():
                maintenance("backup" if choice == "3" else "restore", args.backup)
            return
        if choice == "2":
            serial = find(adb)
            if not serial:
                raise RuntimeError(
                    "Check the USB data cable and drivers, then reopen the installer."
                )
        elif choice != "1":
            return
    if act == "flash" and serial:
        raise RuntimeError(
            "A Car Thing is already running Thing Labs. Do not reflash it during setup."
        )
    if act == "flash" or (act == "setup" and not serial):
        if paired() and not yes(
            "This computer already has a pairing. Confirm you intentionally entered firmware setup for that same unit?"
        ):
            return
        print(
            "Flashing replaces firmware including boot components. It can reset data or leave a device unable to boot."
        )
        print("You will confirm the write separately after backup verification.")
        with exclusive():
            if not maintenance(act, args.backup, args.archive):
                return
        ask("Press Return once you have reconnected the device normally.")
        for _ in range(45):
            time.sleep(2)
            serial = find(adb)
            if serial:
                break
        if not serial:
            raise RuntimeError(
                f"Waiting for ADB timed out. Run {INSTALL} start once Thing Labs has booted. Do not flash again."
            )
    if not serial:
        raise RuntimeError("Connect a Car Thing running Thing Labs 8.9.2 via USB.")
    connect(adb, serial, act != "start")


if __name__ == "__main__":
    os.umask(0o077)
    sys.stdout.reconfigure(line_buffering=True)
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        sys.exit("\nCancelled.")
    except sp.CalledProcessError as e:
        message = (e.stderr or "").strip() if isinstance(e.stderr, str) else ""
        sys.exit(
            message
            or "Setup stopped because a required step failed. See the message above."
        )
    except (OSError, RuntimeError, sp.TimeoutExpired, ValueError) as e:
        sys.exit("Setup stopped · " + str(e))
