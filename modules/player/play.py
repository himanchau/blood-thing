#!/usr/bin/env python3
"""Temporary USB session. Build and test commands never invoke this launcher."""

import argparse
import hashlib
import http.client
import os
import re
import secrets
import select
import shutil
import signal
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

import sources

ROOT = sources.ROOT
SERIAL = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"
SESSION = r"/var/dash-player-[A-Za-z0-9]{6}"


class Failure(Exception):
    """Safe to print, no raw device or provider output."""


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ready(process, stream, prefix):
    if (
        select.select([stream], [], [], 12)[0]
        and stream.readline(256).startswith(prefix)
        and process.poll() is None
    ):
        return
    raise Failure("The USB transport or Mac audio receiver did not start.")


class Device:
    def __init__(self, adb, serial):
        if not adb or not re.fullmatch(SERIAL, serial):
            raise Failure(
                "Set DASH_SERIAL to the paired Car Thing and put adb on PATH or set ADB."
            )
        self.cmd = [adb, "-s", serial]
        self.children = []
        self.path = None
        self.staged = False
        self.tag = secrets.token_hex(16)

    def run(self, *args, timeout=15):
        return (
            sp.run(
                self.cmd + list(args),
                stdin=sp.DEVNULL,
                capture_output=True,
                check=True,
                timeout=timeout,
            )
            .stdout.decode(errors="replace")
            .strip()
        )

    def shell(self, command, timeout=15):
        # A legacy ADB shell can report exit code zero for a failed command.
        # Require a trailer from outside the command's subshell as well.
        if not self.path or not re.fullmatch(SESSION, self.path):
            raise Failure("No private staging directory.")
        wrapped = (
            f"cd {self.path} || exit 1\n(\n{command}\n)\nrc=$?\necho DASH_EXIT_$rc"
        )
        output = self.run("shell", wrapped, timeout=timeout)
        if not output.endswith("DASH_EXIT_0"):
            raise Failure(
                "A device step failed. Check Dash, available space and the staged runtime."
            )
        return output[: -len("DASH_EXIT_0")].strip()

    def create(self):
        rows = self.run("devices", "-l").splitlines()
        if (
            sum(
                row.split()[:2] == [self.cmd[-1], "device"]
                and " usb:" in row
                and "product:spotify-car-thing" in row
                and "model:Car_Thing" in row
                for row in rows
            )
            != 1
        ):
            raise Failure("Expected exactly one matching Car Thing over USB.")
        # Do not provision unknown devices, use ADB reverse or touch firmware.
        check = self.run(
            "shell",
            """set -e
test "$(id -u)" = 0
test -x /var/blood-thing/current/blood-thing
test -c /dev/dri/card0
test ! -e /run/dash-wayland
test ! -e /run/dash-player.lock
test ! -e /run/dash-panel-test.lock
test "$(cat /proc/sys/vm/watermark_scale_factor)" = 10
supervisorctl status blood-thing | grep -q RUNNING
df -k /var | awk 'END{if ($4+0>=1048576)print "ready"}'""",
        )
        if check != "ready":
            raise Failure("Check Dash KMS, Supervisor, and 1 GiB available on /var.")
        directory = self.run("shell", "umask 077 && mktemp -d /var/dash-player-XXXXXX")
        if not re.fullmatch(SESSION, directory):
            raise Failure("Unexpected staging directory.")
        self.path = directory
        self.shell("umask 077 && echo " + self.tag + " > .owner")

    def upload(self, files):
        if not files or len({p.name for p in files}) != len(files):
            raise Failure("Invalid staging list.")
        lines = []
        for p in files:
            if (
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", p.name)
                or not p.is_file()
                or p.is_symlink()
            ):
                raise Failure(
                    "A required build output is missing. See modules/player/README.md."
                )
            lines.append(digest(p) + "  " + p.name)
        self.run("push", *map(str, files), self.path + "/", timeout=300)
        self.shell(
            "printf '%s\\n' "
            + " ".join("'" + line + "'" for line in lines)
            + " | sha256sum -c -",
            90,
        )

    def stage(self, service):
        name = "dash-tunnel" if service == "youtube" else "x-tunnel"
        files = [
            ROOT / "runtime/out/root.tgz",
            ROOT / "display/panel",
            ROOT / "display/guard.sh",
            ROOT / "tunnel" / name,
        ]
        files.extend(
            ROOT / "receiver" / f
            for f in ["site", "viewer", "trim", "session.sh", "cleanup.sh"]
        )
        if service == "youtube":
            files.append(ROOT / "audio/dash-audio")
        self.upload(files)
        self.staged = True
        self.shell(
            f"""set -eu
chmod 700 panel viewer site trim {name} {"dash-audio" if service == "youtube" else ""}
mkdir root
tar xmzf root.tgz -C root
chmod 1777 root/dev/shm root/var/lib/xkb root/tmp root/tmp/.X11-unix root/tmp/.ICE-unix root/var/tmp
chown 29988:29988 root/home/dash root/home/dash/profile root/home/dash/profile/user.js
rm root.tgz
sh root/usr/lib/dash/init-machine-id root
./trim""",
            240,
        )

    def spawn(self, command, **opts):
        child = sp.Popen(
            command, stdin=opts.pop("stdin", sp.DEVNULL), start_new_session=True, **opts
        )
        self.children.append(child)
        return child

    def start(self, service, html, seconds):
        with tempfile.TemporaryDirectory() as temp:
            page = Path(temp) / "page.html"
            page.write_text(html)
            self.upload([page])
        self.shell(f"echo {int(time.time())} >root/utc && chmod 644 root/utc")
        name = "dash-tunnel" if service == "youtube" else "x-tunnel"
        relay = self.spawn(
            [
                sys.executable,
                "-B",
                ROOT / "tunnel/tunnel.py",
                self.path + "/" + name,
                "--service",
                service,
                "--adb",
                self.cmd[0],
                "--serial",
                self.cmd[-1],
            ],
            stdout=sp.PIPE,
            stderr=sp.DEVNULL,
        )
        ready(relay, relay.stdout, b"Ready on device")
        if service == "youtube":
            audio = self.spawn(
                self.cmd
                + [
                    "shell",
                    "-e",
                    "none",
                    f"cd {self.path} && stty raw -echo && exec timeout -k 2 {seconds + 30} ./dash-audio 2>/dev/null",
                ],
                stdout=sp.PIPE,
                stderr=sp.DEVNULL,
            )
            sink = self.spawn(
                [ROOT / "audio/play", "--play"], stdin=audio.stdout, stderr=sp.PIPE
            )
            audio.stdout.close()
            ready(sink, sink.stderr, b"Private audio ready")
        print("Click the wheel to pause or resume. Press Back to leave.", flush=True)
        self.shell(f"exec sh session.sh {seconds} {service}", seconds + 90)
        # Some older ADB transports do not propagate the remote exit code.
        result = self.shell("""if grep -q ' playing$' state.log && ! grep -qE ' (failure|error|codec)$' state.log &&
            test -e complete && test "$(cat /proc/sys/vm/watermark_scale_factor)" = 10 &&
            supervisorctl status blood-thing | grep -q RUNNING; then echo ok; fi""")
        if result != "ok":
            raise Failure("Playback or launcher restoration could not be confirmed.")

    def close(self):
        try:
            if self.path and self.staged:
                self.shell(
                    'test "$(cat .owner)" = ' + self.tag + " && echo stop >stop && "
                    "if test -f cleanup.sh; then sh cleanup.sh; fi"
                )
        finally:
            for p in reversed(self.children):
                if p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=3)
                    except sp.TimeoutExpired:
                        p.kill()
                        p.wait()
        if self.path:
            # Do not remove a live root, an unowned directory or a different session.
            result = self.shell(
                f"""set -eu
test "$(cat .owner)" = {self.tag}
i=0
while test -e /run/dash-player.lock || test -e /run/dash-panel-test.lock; do
    i=$((i+1)); test "$i" -le 30 || exit 2; sleep 1
done
test "$(cat /proc/sys/vm/watermark_scale_factor)" = 10
supervisorctl status blood-thing | grep -q RUNNING
test "$(pwd -P)" = {self.path}
cd /var
rm -rf {self.path}
test ! -e {self.path} && echo clean""",
                60,
            )
            if result != "clean":
                raise Failure(
                    "Confirm that Dash returned and the temporary directory is gone."
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--usb",
        action="store_true",
        required=True,
        help="stage and run on the paired device",
    )
    parser.add_argument(
        "--seconds", type=int, default=14400, help="session guard (45 to 14400 seconds)"
    )
    sub = parser.add_subparsers(dest="action", required=True)
    yt = sub.add_parser("youtube")
    yt.add_argument("id_or_url")
    yt.add_argument("--start", type=int, default=0)
    sub.add_parser("handoff", help="arm preset 2 for a single YouTube wheel press")
    x = sub.add_parser("x")
    x.add_argument("url", help="public video.twimg.com playlist or public X post")
    x.add_argument(
        "--lookup-public",
        action="store_true",
        help="send the public handle and post ID to api.fxtwitter.com",
    )
    args = parser.parse_args()
    if not 45 <= args.seconds <= 14400:
        parser.error("Use 45 to 14400 seconds")
    service = "x" if args.action == "x" else "youtube"
    device = Device(
        shutil.which(os.environ.get("ADB", "adb")), os.environ.get("DASH_SERIAL", "")
    )
    if service == "x":
        html = sources.page("x", sources.x_playlist(args.url, args.lookup_public))
    elif args.action == "youtube":
        html = sources.page("youtube", args.id_or_url, args.start)
    else:
        env = sources.handoff_env(device.cmd[0], device.cmd[-1])
    try:
        device.create()
        print("Staging a private browser on /var. Keep USB connected.", flush=True)
        device.stage(service)
        if args.action == "handoff":
            html = sources.handoff(env)
        device.start(service, html, args.seconds)
    finally:
        try:
            device.close()
        except Exception:
            if device.path:
                print(
                    "Check the Dash service and temporary directory",
                    device.path,
                    file=sys.stderr,
                )
            raise
    print("Dash restored. Temporary player removed.")


if __name__ == "__main__":

    def interrupt(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    try:
        main()
    except Failure as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        sys.exit("Interrupted.")
    except (
        OSError,
        http.client.HTTPException,
        sp.SubprocessError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
    ):
        sys.exit(
            "Could not start or finish playback. Check the public source, USB connection and build outputs."
        )
