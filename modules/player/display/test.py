"""Mac-only checks. The guard is run against local dummy files and mock commands."""

import os
import struct
import subprocess as sp
import tempfile
from pathlib import Path

here = Path(__file__).resolve().parent
os.chdir(here)
sp.run(["sh", "-n", "guard.sh"], check=True)
with tempfile.TemporaryDirectory(dir=here) as name:
    tmp = Path(name)
    native = here.parents[2] / "native"
    test = tmp / "check-host"
    sp.run(
        [
            "cc",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-O2",
            f"-I{native}",
            "panel.c",
            native / "surface.c",
            native / "kms.c",
            "-o",
            test,
        ],
        check=True,
    )
    header = struct.pack(
        ">25I",
        160,
        7,
        2,
        24,
        480,
        288,
        0,
        0,
        32,
        0,
        32,
        32,
        1920,
        4,
        0xFF0000,
        0xFF00,
        0xFF,
        8,
        256,
        256,
        480,
        288,
        0,
        0,
        0,
    )
    frame = header.ljust(3232, b"\0") + bytes([19, 38, 57, 0]) * (480 * 288)
    src = tmp / "screen"
    src.write_bytes(frame)

    def check(path, expect, *args):
        p = sp.run(
            [test, "check", path, *args], capture_output=True, check=False, timeout=3
        )
        assert p.returncode == expect, (path, p.returncode, p.stderr)

    check(src, 0)
    check("screen", 3)
    check(src, 2, "12")
    link = tmp / "link"
    link.symlink_to(src)
    check(link, 3)
    fifo = tmp / "fifo"
    os.mkfifo(fifo)
    check(fifo, 3)
    for bad in (
        frame[:-1],
        frame + b"!",
        bytes(len(frame)),
        frame[:16] + struct.pack(">I", 800) + frame[20:],
    ):
        src.write_bytes(bad)
        check(src, 3)
    print("Mac XWD validation passed")
    guard = (
        Path("guard.sh")
        .read_text()
        .replace("/run/", str(tmp) + "/run/")
        .replace("/sys/", str(tmp) + "/sys/")
    )
    guard = guard.replace("timeout ", "./timeout ").replace(
        " supervisorctl ", " ./supervisorctl "
    )
    assert "timeout " not in guard.replace("./timeout ", "")
    assert "supervisorctl " not in guard.replace("./supervisorctl ", "")
    (tmp / "run").mkdir()
    level = tmp / "sys/class/backlight/aml-bl/brightness"
    level.parent.mkdir(parents=True)
    level.write_text("128\n")
    manual = tmp / "run/blood-thing-manual"
    manual.touch()
    (tmp / "guard").write_text(guard)
    for script, body in {
        "panel": """case "$1" in
            probe) exit "$PROBE" ;;
            live) if [ "$CRASH" = 1 ]; then kill -9 $$; fi ;;
        esac
        exit 0""",
        "timeout": 'shift; exec "$@"',
        "supervisorctl": """echo "$@" >> calls
        case "$1/$2" in
            status/blood-thing) if [ -f paused ]; then echo STOPPED; else echo RUNNING; fi ;;
            stop/blood-thing) touch paused; mv run/blood-thing-manual previous; echo 1 > sys/class/backlight/aml-bl/brightness ;;
            start/blood-thing) mv paused resumed ;;
        esac
        exit 0""",
    }.items():
        (tmp / script).write_text("#!/bin/sh\n" + body + "\n")
        (tmp / script).chmod(0o700)
    for duration, probe, crash, expect in (
        ("14401", 0, 0, 2),
        ("10", 5, 0, 5),
        ("10", 0, 0, 0),
        ("10", 0, 1, 137),
    ):
        calls = tmp / "calls"
        calls.write_text("")
        proc = sp.run(
            ["/bin/sh", "guard", "live", str(src), duration],
            cwd=tmp,
            env={"PROBE": str(probe), "CRASH": str(crash), "PATH": "/bin:/usr/bin"},
            timeout=5,
            capture_output=True,
            check=False,
        )
        assert proc.returncode == expect, (proc.stderr, proc.returncode, expect)
        log = calls.read_text()
        if duration == "14401":
            assert "stop" not in log
        else:
            assert "stop blood-thing" in log and "start blood-thing" in log
            assert (
                not (tmp / "paused").exists()
                and not (tmp / "run/dash-panel-test.lock").exists()
            )
            assert level.read_text().strip() == "128" and manual.is_file()
    print(
        "Mocked guard passed duration, probe recovery, clean exit, panel SIGKILL and manual brightness restoration"
    )
