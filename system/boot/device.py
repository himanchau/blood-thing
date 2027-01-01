"""Run the supervisor in scratch RAM on an already paired Dash. No flash or reboot."""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from scripts.native import check_bundle, check_display, read_catalog, validate_image


def verify(condition, message):
    if not condition:
        raise RuntimeError(message)


def stage_root(shell, prefix):
    """Copy the display runtime from this unit into a private tmpfs directory."""
    available = shell("awk '/^MemAvailable:/ {print $2}' /proc/meminfo")
    verify(available.isdigit() and int(available) > 128 * 1024, "Insufficient free RAM")
    minor = shell("awk '$2 == \"mali0\" {print $1}' /proc/misc")
    verify(re.fullmatch("[0-9]{1,3}", minor), "Unknown GPU")
    verify(
        shell("stat -c '%t %T' /dev/mali0") == f"a {int(minor):x}",
        "GPU device mismatch",
    )
    verify(shell("stat -c '%t %T' /dev/dri/card0") == "e2 0", "Unknown DRM device")
    # The driver needs both GPU nodes, even for offscreen surfaces.
    # No block devices, USB, input or permanent mounts enter this root.
    shell(
        prefix + "mkdir rootfs && cd rootfs || exit 1; set -e; umask 077; "
        "mkdir -p dev/dri run/wayland tmp lib usr/lib usr/share/fonts/dejavu; "
        "cp ../supervisor ../dash-lab ../catalog.tsv ../libwave.so .; "
        "cp ../blood-thing dash; "
        "for lib in ld-linux-armhf.so.3 libc.so.6 libdl.so.2 libgcc_s.so.1 "
        "libm.so.6 libpthread.so.0 librt.so.1 libstdc++.so.6; do "
        "cp -L /lib/$lib lib/; done; "
        "for lib in libMali.so libdrm.so.2 libffi.so.7 libfreetype.so.6 "
        "libglib-2.0.so.0 libharfbuzz.so.0 libpcre.so.1 libpng16.so.16 "
        "libwayland-client.so.0 libwayland-server.so.0 libwebp.so.7 libz.so.1; do "
        "cp -L /usr/lib/$lib usr/lib/; done; "
        "for font in NotoSans-Regular.ttf dejavu/DejaVuSans-Bold.ttf "
        "dejavu/DejaVuSansMono.ttf; do cp -L /usr/share/fonts/$font usr/share/fonts/$font; done; "
        "mknod dev/dri/card0 c 226 0; mknod dev/null c 1 3; mknod dev/urandom c 1 9; "
        f"mknod dev/mali0 c 10 {minor}; echo READY",
        "READY",
    )
    print("Scratch root size in KiB:", shell(prefix + "du -sk rootfs").split()[0])


def main():
    isolated = sys.argv[1:] == ["--isolated"]
    if not isolated and sys.argv[1:] != ["--offscreen"]:
        raise SystemExit(
            "Use --offscreen or --isolated for a paired device after verifying its backup."
        )
    pair = (ROOT / ".local/paired-device").read_text().strip()
    verify(re.fullmatch("[A-Za-z0-9._-]{1,64}", pair), "Pair with USB first")
    adb = os.environ.get("ADB") or str(ROOT / ".local/platform-tools/adb")

    def call(*args):
        proc = subprocess.run(
            [adb, "-s", pair, *args],
            capture_output=True,
            check=False,
            timeout=80,
        )
        verify(proc.returncode == 0, "USB connection failed")
        return proc.stdout.decode().strip()

    def shell(command, expect=""):
        result = call("shell", command)
        verify(not expect or result.endswith(expect), "Command failed: " + command[:60])
        return result

    programs = json.loads((HERE / "out/hardware.json").read_text())
    verify(set(programs) == {"dash", "supervisor"}, "Rebuild the supervisor")
    for key, digest in programs.items():
        verify(
            hashlib.sha256((HERE / "out" / key).read_bytes()).hexdigest() == digest,
            "Rebuild the supervisor",
        )
    check_display(call)
    verify(
        "tmpfs /tmp tmpfs" in shell("cat /proc/mounts"), "RAM staging area unavailable"
    )
    verify(shell("cat /proc/1/comm") == "init", "Unknown init")
    bundle = check_bundle(include_apps=True)
    catalog = read_catalog(ROOT / "blood-thing.json", bundle)
    verify(
        catalog.data.encode() == bundle["catalog.tsv"],
        "Only the unchanged portable catalog is supported",
    )
    captures = HERE / ("out/isolated" if isolated else "out/device")
    captures.mkdir(mode=0o700, exist_ok=True)
    remote = shell("umask 077; mktemp -d /tmp/dash-blood-XXXXXX")
    verify(
        re.fullmatch("/tmp/dash-blood-[A-Za-z0-9]{6}", remote),
        "Cannot allocate scratch directory",
    )
    try:
        # Hardware never receives the VM kernel, the VM /init or a poweroff binary.
        for name, path in [
            ("supervisor", HERE / "out/supervisor"),
            ("dash", HERE / "out/dash"),
            *[
                (n, ROOT / "installer/bundle" / n)
                for n in ("libwave.so", "catalog.tsv", "blood-thing")
            ],
        ]:
            data = path.read_bytes()
            if name in programs:
                verify(
                    hashlib.sha256(data).hexdigest() == programs[name],
                    "Hardware binary changed",
                )
            if name in bundle:
                verify(data == bundle[name], "Bundle changed")
            dst = f"{remote}/{name}"
            call("push", path, dst)
            verify(
                shell("sha256sum " + dst).split()[0]
                == hashlib.sha256(data).hexdigest(),
                "Transfer mismatch",
            )
        prefix = f"cd {remote} && ulimit -c 0 && "
        shell(
            prefix
            + "chmod 700 supervisor dash blood-thing && mkdir cage cage/run && cp supervisor dash cage/ && touch dash-lab cage/dash-lab cage/isolated cage/fail-once && echo OK",
            "OK",
        )
        # Only static ARM files and the marker flags are accessible to the child.
        output = shell(
            prefix + "timeout 8 chroot cage /supervisor && echo DONE", "DONE"
        )
        verify(
            output.count("restarting app") == 1
            and "injected app failure" in output
            and "Snake press, turn, tick, pause OK" in output
            and "app reaped cleanly" in output,
            "Recovery sequence not observed",
        )
        print(output, flush=True)
        # The existing native binary's --check mode draws offscreen, without input grabs.
        def render(command):
            output = shell(prefix + command + " && echo DONE")
            verify(
                output.endswith("DONE")
                and "CHECKED" in output
                and "CLOSED" in output
                and "app reaped cleanly" in output
                and "restarting app" not in output,
                "Launcher self-test failed. Check the GPU and Wayland socket.",
            )

        render("cp blood-thing dash && timeout 70 ./supervisor")
        if isolated:
            stage_root(shell, prefix)
            mount = shell("awk '$5 == \"/tmp\" {print}' /proc/self/mountinfo")
            verify(
                len(mount.splitlines()) == 1 and " - tmpfs " in mount
                and "shared:" not in mount,
                "Expected a private /tmp mount",
            )
            # The only bind is a socket inside a short-lived mount namespace.
            # Check that unshare really switched namespaces before mounting.
            render(
                'parent=$(readlink /proc/self/ns/mnt) && export parent && '
                "timeout 70 unshare -m sh -c '"
                'child=$(readlink /proc/self/ns/mnt) && test -n "$child" && '
                'test -n "$parent" && test "$parent" != "$child" && '
                "test -S /run/wayland/wayland-0 && touch rootfs/run/wayland/wayland-0 && "
                "mount -o bind /run/wayland/wayland-0 rootfs/run/wayland/wayland-0 && "
                "exec chroot rootfs /supervisor'"
            )
        names = [f"app-{i}" for i in range(len(catalog.ids))] + [
            "menu",
            "settings",
            "dash-boot",
            "dash-spin",
            "dash-grid",
        ]
        for name in names:
            path = captures / (name + ".ppm")
            if isolated:
                hashes = shell(prefix + f"sha256sum {path.name} rootfs/{path.name}")
                digests = [line.split()[0] for line in hashes.splitlines()]
                verify(
                    len(digests) == 2 and re.fullmatch("[0-9a-f]{64}", digests[0])
                    and digests[0] == digests[1],
                    f"{name} differs from the reference frame",
                )
            call("pull", remote + "/" + path.name, path)
            validate_image(path.read_bytes())
        print(
            f"Blood supervisor launched Dash and reaped it after {len(names)} valid 800 × 480 GPU readbacks."
        )
        if isolated:
            print("All isolated frames matched this run’s reference images.")
    finally:
        shell(
            f"cd /tmp && test -r /proc/self/mountinfo && "
            f"! grep -F {remote}/ /proc/self/mountinfo && "
            f"rm -r {remote} && test ! -e {remote} && echo CLEAN",
            "CLEAN",
        )


if __name__ == "__main__":
    main()
