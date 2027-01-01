"""Per-user login registration and a paired-device USB reconnect watcher."""

import json
import os
import plistlib
import re
import signal
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from . import runtime, wireless
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import runtime
    import wireless

ENTRY = Path(__file__).resolve()
ROOT = ENTRY.parents[1]


@dataclass(frozen=True)
class Job:
    label: str
    path: Path
    data: bytes
    args: list[str]


def job(
    serial,
    adb,
    *,
    platform=sys.platform,
    home=None,
    app_data=None,
    python=sys.executable,
    entry=ENTRY,
):
    """Keep the existing label so the previous watcher can still be disabled."""
    if not re.fullmatch(r"[A-Za-z0-9][.a-zA-Z0-9_-]{0,95}", serial):
        raise ValueError("Expected a paired USB serial")
    label = "org.blood-thing.usb." + wireless.fingerprint(serial)[:16]
    args = [str(python), "-I", "-B", str(entry), "watch", serial, str(adb)]
    if any(re.search(r"[\r\n\x00]", arg) for arg in args):
        raise ValueError("Invalid login item path")
    home = Path(home or Path.home())
    if platform == "darwin":
        path = home / "Library/LaunchAgents" / (label + ".plist")
        data = plistlib.dumps(
            {"Label": label, "RunAtLoad": True, "ProgramArguments": args}
        )
    elif platform == "linux":
        path = home / ".config/systemd/user" / (label + ".service")
        command = " ".join(
            json.dumps(arg.replace("%", "%%").replace("$", "$$"), ensure_ascii=False)
            for arg in args
        )
        data = (
            f"[Unit]\nDescription=Dash USB watcher {label}\n"
            f"[Service]\nType=simple\nExecStart={command}\n"
            "[Install]\nWantedBy=default.target\n"
        ).encode()
    elif platform == "win32" and (app_data or os.getenv("APPDATA")):
        if any('"' in arg for arg in args):
            raise ValueError("Invalid Startup command")
        path = (
            Path(app_data or os.environ["APPDATA"])
            / "Microsoft/Windows/Start Menu/Programs/Startup"
            / (label + ".runtime.cmd")
        )
        command = " ".join('"' + arg.replace("%", "%%") + '"' for arg in args)
        data = (
            f"@echo off\r\nrem {label}\r\nsetlocal DisableDelayedExpansion\r\n"
            f'start "" /min {command}\r\n'
        ).encode()
    else:
        raise RuntimeError(
            "Auto-launch supports macOS, Linux with user systemd and Windows"
        )
    return Job(label, path, data, args)


def activate(enable, spec):
    def run(*cmd):
        subprocess.run(cmd, check=True, capture_output=True, timeout=15)

    if sys.platform == "darwin":
        run(
            "/bin/launchctl",
            "bootstrap" if enable else "bootout",
            f"gui/{os.getuid()}",
            str(spec.path),
        )
    elif sys.platform == "linux":
        if enable:
            run("systemctl", "--user", "daemon-reload")
        run(
            "systemctl",
            "--user",
            "enable" if enable else "disable",
            "--now",
            spec.label + ".service",
        )
    elif enable:
        subprocess.Popen(
            spec.args,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def configure(action, serial, adb="", *, change=activate, **options):
    if action not in ("status", "enable", "disable"):
        raise ValueError("Use enable, disable or status")
    if action == "enable" and not adb:
        adb = runtime.available()
        if not adb:
            raise RuntimeError(
                "Set ADB to the absolute path to Android Platform Tools adb"
            )
    spec = job(serial, adb, **options)
    path = spec.path
    # The previous Windows watcher only polls the existence of its Startup
    # file. Use a different name so a quick disable/enable cannot revive it.
    if path.name.endswith(".runtime.cmd"):
        legacy = path.with_name(spec.label + ".cmd")
        if legacy.exists() or legacy.is_symlink():
            if path.exists() or path.is_symlink():
                raise RuntimeError(
                    "Both legacy and current login items are present. Check Startup."
                )
            if action == "enable":
                raise RuntimeError(
                    "Disable the previous login item before changing paths"
                )
            path = legacy
    if path.is_symlink():
        raise RuntimeError("Refusing to change a symlinked login item")
    exists = path.exists()
    previous = path.read_bytes() if exists else b""
    if exists and spec.label.encode() not in previous:
        raise RuntimeError("Refusing to replace an unrelated login item")
    if action == "status":
        if exists and ENTRY.name.encode() not in previous:
            print(
                "Legacy registration found. Run autoboot disable, then autoboot enable."
            )
        return exists
    if action == "disable":
        if exists:
            try:
                change(False, spec)
            finally:
                path.unlink(missing_ok=True)
        return False
    if exists:
        if previous != spec.data:
            raise RuntimeError("Disable the previous login item before changing paths")
        return True
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(spec.data)
    try:
        change(True, spec)
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return True


def probe(adb, serial):
    try:
        result = subprocess.run(
            [
                adb,
                "-s",
                serial,
                "shell",
                (
                    "if pidof blood-thing >/dev/null; then echo busy; "
                    "elif test -S /run/wayland/wayland-0; then echo ready; fi"
                ),
            ],
            check=False,
            timeout=4,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "waiting"
    if result.returncode:
        if re.search(r"device .*not found|no devices", result.stderr, re.IGNORECASE):
            return "absent"
        return "waiting"
    return result.stdout.strip()


@dataclass
class Reconnect:
    """Pause on manual exits until USB really disconnects. Bound failed starts."""

    held: bool = False
    running: bool = False
    failures: int = 0

    def step(self, state):
        if self.running:
            return False
        if state == "absent":
            self.held = False
            self.failures = 0
        if state == "busy":
            self.held = True
        self.running = not self.held and state == "ready"
        return self.running

    def closed(self, code):
        self.running = False
        if code not in (0, 75):
            self.failures += 1
        self.held = code in (0, 75) or self.failures >= 3


def watch(serial, adb):
    spec = job(serial, adb)
    state = Reconnect()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    child = None
    persistent = False
    try:
        while (
            not stop.is_set()
            and spec.path.is_file()
            and spec.path.read_bytes() == spec.data
        ):
            if child is not None and (code := child.poll()) is not None:
                state.closed(code)
                if persistent and code == 0:
                    state.step("absent")
                child = None
            if child is None:
                persistent = wireless.marked(serial)
                if state.step("ready" if persistent else probe(adb, serial)):
                    child = subprocess.Popen(
                        [sys.executable, "-I", "-B", "scripts/native.py", serial],
                        cwd=ROOT,
                        env={
                            **os.environ,
                            "ADB": adb,
                            "DASH_PYTHON": sys.executable,
                            "BLOOD_THING_BUNDLE": "1",
                            "BLOOD_THING_AUTO": "1",
                        },
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                    )
            stop.wait(2)
    finally:
        if child and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    os.umask(0o077)
    try:
        if len(sys.argv) == 4 and sys.argv[1] == "watch":
            watch(sys.argv[2], sys.argv[3])
        elif len(sys.argv) == 3:
            enabled = configure(sys.argv[1], sys.argv[2])
            print(
                "USB auto-launch", "enabled" if enabled else "disabled", "for this user"
            )
        else:
            sys.exit("Usage: autoboot.py enable|disable|status SERIAL")
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as e:
        sys.exit("Auto-launch · " + str(e))
