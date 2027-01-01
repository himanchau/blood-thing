"""Run the verified portable ARM bundle or attach to a paired standalone display."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bridge.session import HOST_ERRORS, Session, pack_catalog, request, snapshot_records
from bridge.transport import Busy, Hub, Lease, installed
from installer.standalone import check_bundle

LOCAL = ROOT / ".local"
CAPTURES = LOCAL / "native-captures"
MAGIC = b"P6\n800 480\n255\n"


def read_catalog(config, bundle):
    return pack_catalog(
        json.loads(bundle["apps.json"]),
        json.loads(config.read_bytes()),
        int(os.getenv("BLOOD_THING_STRANDS", "16")),
    )


def device(adb, serial, *args):
    try:
        proc = subprocess.run(
            [adb, "-s", serial, *args],
            capture_output=True,
            check=True,
            timeout=35,
            text=True,
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise RuntimeError(
            "Cannot complete USB operation. Check the data cable."
        ) from exc
    return proc.stdout.strip()


def check_display(call):
    info = call(
        "shell",
        "cat /etc/superbird/version; id -u; test -f "
        "/usr/share/qt-superbird-app/webapp/index.html && "
        "test -x /usr/bin/supervisorctl && echo screen-ready",
    )
    if (
        "SHORT_VERSION v8.9.2-release" not in info
        or "0" not in info.splitlines()
        or "screen-ready" not in info.splitlines()
    ):
        raise RuntimeError(
            "Expected supported Car Thing firmware with authorized USB debugging"
        )


def validate_image(ppm):
    if (
        len(ppm) != len(MAGIC) + 800 * 480 * 3
        or not ppm.startswith(MAGIC)
        or max(ppm) <= 130
    ):
        raise RuntimeError("Invalid 800 × 480 GPU readback")


def check(call, remote, catalog, command):
    result = call("shell", command + " --check")
    if "CHECKED" not in result or not result.endswith("CLOSED"):
        raise RuntimeError("Offscreen check failed")
    CAPTURES.mkdir(parents=True, mode=0o700, exist_ok=True)
    names = [f"app-{i}" for i in range(len(catalog.ids))]
    names += ["menu", "settings", "dash-boot", "dash-spin", "dash-grid"]
    marks = {}
    for i, name in enumerate(names):
        dest = CAPTURES / (name + ".ppm")
        call("pull", f"{remote}/{name}.ppm", dest)
        ppm = dest.read_bytes()
        validate_image(ppm)
        if name in ("menu", "dash-grid", "dash-spin"):
            marks[name] = b"".join(
                ppm[pos : pos + 240]
                for pos in (len(MAGIC) + y * 2400 for y in range(72))
            )
        print(catalog.ids[i] if i < len(catalog.ids) else name, flush=True)
    if marks["menu"] != marks["dash-grid"] or marks["menu"] == marks["dash-spin"]:
        raise RuntimeError("Dash did not glance or settle correctly")
    print("GPU readback verified at 800 × 480 · .local/native-captures/", flush=True)


def snapshot(call, remote, command, app, settled, data, tmp):
    source = tmp / "frame.tsv"
    source.write_bytes(data.encode())
    call("push", source, remote + "/frame.tsv")
    call(
        "shell",
        command
        + " --snapshot "
        + app
        + (" --settled" if settled else "")
        + " <frame.tsv",
    )
    image = tmp / "snapshot.ppm"
    call("pull", remote + "/snapshot.ppm", image)
    ppm = image.read_bytes()
    validate_image(ppm)
    png = subprocess.run(
        ["magick", "ppm:-", "png:-"],
        input=ppm,
        stdout=subprocess.PIPE,
        check=True,
        timeout=10,
    ).stdout
    CAPTURES.mkdir(parents=True, mode=0o700, exist_ok=True)
    dest = (
        CAPTURES
        / f"{app}-{'settled-' if settled else ''}{time.time_ns() // 1000000}.png"
    )
    with dest.open("xb") as output:
        output.write(png)
    print("Captured", dest.relative_to(ROOT))


async def live_host(stop):
    async def alive():
        try:
            info = await request("/boot")
            return info.get("native") and not info.get("preview")
        except HOST_ERRORS:
            return False

    if await alive():
        return None
    binary = ROOT / ("blood_thing.exe" if os.name == "nt" else "blood_thing")
    if not binary.exists():
        print(
            "Local apps ready · start the Blood host for live services and MCP",
            flush=True,
        )
        return None
    proc = await asyncio.create_subprocess_exec(
        binary,
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(25):
            if stop.is_set() or proc.returncode is not None:
                break
            await asyncio.sleep(0.1)
            if await alive():
                return proc
    except BaseException:
        await terminate(proc)
        raise
    await terminate(proc)
    if not stop.is_set():
        raise RuntimeError("Cannot start local Blood host on port 8174")


async def terminate(proc):
    if proc and proc.returncode is None:
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 2)
        except TimeoutError:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass


async def temporary(adb, serial, command, catalog, stop):
    proc = await asyncio.create_subprocess_exec(
        adb,
        "-s",
        serial,
        "shell",
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        limit=4096,
    )
    link = Session(catalog, lambda text: proc.stdin.write(text.encode()))
    ready = False
    deadline = time.monotonic() + 20
    next_tick = 0
    try:
        while not stop.is_set():
            now = time.monotonic()
            if not ready and now > deadline:
                raise RuntimeError("Native shell did not become ready")
            if ready and now >= next_tick:
                next_tick = now + 0.6
                link.tick()
            try:
                data = await asyncio.wait_for(proc.stdout.readline(), 0.3)
            except TimeoutError:
                continue
            if not data:
                raise RuntimeError("Native shell interrupted")
            message = data.decode().rstrip("\r\n")
            if message == "READY":
                ready = True
                print("Native shell ready · Hold Back for 1.5 s to exit", flush=True)
            elif message == "CLOSED" and ready:
                return
            elif ready:
                link.receive(message)
        proc.stdin.write(b"Q\n")
        await asyncio.wait_for(proc.wait(), 2.5)
    finally:
        link.dispose()
        await terminate(proc)


async def launch(adb, serial, catalog, bundle, args, stop):
    def call(*command):
        return device(adb, serial, *command)

    check_display(call)
    backend = ""
    if args.check or args.snapshot:
        # This Mali driver refuses a second EGL display during direct scanout.
        # Never stop the user's display implicitly to run a diagnostic.
        display = call(
            "shell",
            "if [ -f /etc/supervisor.d/blood-thing-native.conf ] && "
            "[ ! -e /run/dash-wayland ] && "
            "grep -q DASH_KMS_GUARD /etc/init.d/S51Weston && "
            "! pidof weston >/dev/null; then "
            "if pidof blood-thing >/dev/null; then echo busy; else echo kms; fi; "
            "else echo wayland; fi",
        )
        if display == "busy":
            raise RuntimeError(
                "Direct display is active. Use Open Mirror for live frames or stop "
                "standalone before this check and start it again afterward."
            )
        if display == "kms":
            backend = "export DASH_DISPLAY=kms && "
    records = await snapshot_records(catalog, args.snapshot) if args.snapshot else None
    with tempfile.TemporaryDirectory(prefix="dash-runtime-") as directory:
        tmp = Path(directory)
        remote = call("shell", "mktemp -d /tmp/blood-runtime-XXXXXX")
        if not re.fullmatch("/tmp/blood-runtime-[a-zA-Z0-9]{6}", remote):
            raise RuntimeError("Could not allocate temporary runtime")
        try:
            for name in ("blood-thing", "libwave.so", "catalog.tsv"):
                data = catalog.data.encode() if name == "catalog.tsv" else bundle[name]
                path = tmp / name
                path.write_bytes(data)
                dest = f"{remote}/{name}"
                call("push", path, dest)
                if not call("shell", f"sha256sum {dest}").startswith(
                    hashlib.sha256(data).hexdigest() + " "
                ):
                    raise RuntimeError("USB verification failed for " + name)
            command = (
                f"cd {remote} && chmod 700 blood-thing && ulimit -c 0 && "
                + ("" if args.check or args.snapshot else "stty raw -echo && ")
                + backend
                + "export XDG_RUNTIME_DIR=/run/wayland WAYLAND_DISPLAY=wayland-0 "
                "LD_LIBRARY_PATH=. && exec ./blood-thing"
            )
            if args.snapshot:
                snapshot(
                    call, remote, command, args.snapshot, args.settled, records, tmp
                )
            elif args.check:
                check(call, remote, catalog, command)
            else:
                await temporary(adb, serial, command, catalog, stop)
        finally:
            call(
                "shell",
                f"cd {remote} && rm -f blood-thing libwave.so catalog.tsv app-*.ppm "
                f"menu.ppm settings.ppm dash-*.ppm frame.tsv snapshot.ppm && cd /tmp && rmdir {remote}",
            )


async def follow(lease, report, stop):
    watcher = asyncio.create_task(lease.follow(report))
    done = asyncio.create_task(stop.wait())
    try:
        await asyncio.wait([watcher, done], return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in (watcher, done):
            task.cancel()
        await asyncio.gather(watcher, done, return_exceptions=True)


async def attach(adb, serial, catalog, bundle, config, lease, report, stop):
    def publish(mode):
        lease.publish(mode)
        report(mode)

    hub = Hub(catalog, adb, serial, stop, publish)
    stamp = config.stat().st_mtime_ns
    report("offline")
    try:
        while not stop.is_set():
            hub.step()
            try:
                current = config.stat().st_mtime_ns
                if current != stamp:
                    stamp = current
                    hub.update(read_catalog(config, bundle))
            except (OSError, ValueError, KeyError, TypeError):
                print("Keeping previous catalog · check configuration", file=sys.stderr)
            try:
                await asyncio.wait_for(stop.wait(), 0.6)
            except TimeoutError:
                pass
    finally:
        await hub.shutdown()


def arguments():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("--menu", action="store_true")
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument("--check", action="store_true")
    verification.add_argument("--snapshot")
    parser.add_argument("--settled", action="store_true")
    parser.add_argument("serial", nargs="?")
    return parser.parse_args()


async def main():
    args = arguments()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))

    def report(mode, owner="owned"):
        if args.menu and not stop.is_set():
            print(f"DASH\t{owner}\t{mode}", flush=True)
        elif not args.menu:
            print("Dash bridge · " + mode, flush=True)

    pairing = LOCAL / "paired-device"
    serial = args.serial or (pairing.read_text().strip() if pairing.exists() else "")
    if args.menu:
        if (
            args.serial
            or args.check
            or args.snapshot
            or args.settled
            or not serial
            or os.environ.get("BLOOD_THING_BUNDLE") != "1"
            or not installed(serial)
        ):
            report("unpaired")
            return

        def control():
            if not os.read(0, 4096):
                loop.remove_reader(0)
                stop.set()

        loop.add_reader(0, control)
    if not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,95}", serial):
        raise RuntimeError("Use one paired USB device")
    if args.settled and not args.snapshot:
        raise RuntimeError("Use --settled with --snapshot")
    local_adb = LOCAL / "platform-tools" / ("adb.exe" if os.name == "nt" else "adb")
    adb = os.environ.get("ADB") or (str(local_adb) if local_adb.exists() else "adb")
    config = Path(os.environ.get("BLOOD_THING_CONFIG") or ROOT / "blood-thing.json")
    bundle = check_bundle(include_apps=True)
    catalog = read_catalog(config, bundle)
    if args.check or args.snapshot:
        return await launch(adb, serial, catalog, bundle, args, stop)
    automatic = args.menu or os.environ.get("BLOOD_THING_AUTO") == "1"
    lease = Lease(serial, automatic, stop)
    try:
        await lease.acquire()
    except Busy:
        if not args.menu:
            raise
        return await follow(lease, report, stop)
    host = None
    try:
        host = await live_host(stop)
        if not stop.is_set():
            if installed(serial):
                await attach(adb, serial, catalog, bundle, config, lease, report, stop)
            else:
                await launch(adb, serial, catalog, bundle, args, stop)
    finally:
        await terminate(host)
        await lease.release()
    if args.menu and lease.pending:
        stop.clear()
        await asyncio.sleep(0.3)
        if not stop.is_set():
            await follow(lease, report, stop)


if __name__ == "__main__":
    os.chdir(ROOT)
    os.umask(0o077)
    os.environ.setdefault("DASH_PYTHON", sys.executable)
    try:
        asyncio.run(main())
    except Busy:
        sys.exit(75)
    except (
        RuntimeError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        print(
            "Native deck ·",
            str(error)
            if isinstance(error, RuntimeError)
            else "Check pairing, configuration and local dependencies",
            file=sys.stderr,
        )
        sys.exit(1)
