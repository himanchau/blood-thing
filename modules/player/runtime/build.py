#!/usr/bin/env python3
"""Assemble an unprivileged ARM64 browser root, without running Debian maintainer scripts."""

import argparse
import gzip
import io
import os
import shutil
import struct
import subprocess
import tarfile
import tempfile
from pathlib import Path, PurePosixPath

from packages import CACHE, digest, packages, refresh, require

APP = Path(__file__).resolve().parent
OUTPUT = Path("out")
BIN = {"usr/bin/dash", "usr/bin/Xvfb", "usr/bin/xkbcomp", "usr/bin/pulseaudio"}
FIREFOX = "usr/lib/firefox-esr/"
LIB = "usr/lib/aarch64-linux-gnu/"
PULSE = {
    "module-pipe-sink.so",
    "module-native-protocol-unix.so",
    "libprotocol-native.so",
}
DATA = (
    "etc/fonts/",
    "etc/firefox-esr/",
    "etc/pulse/",
    "etc/ssl/openssl.cnf",
    "usr/share/X11/",
    "usr/share/fonts/",
    "usr/share/fontconfig/",
    "usr/share/ca-certificates/",
    "usr/share/gtk-3.0/",
    "usr/share/glib-2.0/schemas/",
    "usr/share/firefox-esr/",
    "usr/share/mozilla/",
    "usr/share/libthai/",
    "usr/share/alsa/",
    "usr/share/pulseaudio/",
    "usr/share/mime/",
    "usr/share/libdrm/",
    "usr/share/common-licenses/",
)
WRITABLE = {
    "tmp",
    "var/tmp",
    "dev/shm",
    "tmp/.X11-unix",
    "tmp/.ICE-unix",
    "var/lib/xkb",
}


def wanted(name):
    p = PurePosixPath(name)
    if name in BIN or name == "usr/lib/ld-linux-aarch64.so.1":
        return True
    if name.startswith("usr/lib/pulse-"):
        return p.name in PULSE
    if name.startswith(LIB):
        return ".so" in p.name
    if name.startswith("usr/share/doc/"):
        return p.name == "copyright"
    return name.startswith((FIREFOX, *DATA))


def payload(deb):
    # A .deb is an ar file. Read only its data member, never scripts or devices.
    with deb.open("rb") as source:
        require(source.read(8) == b"!<arch>\n", "Invalid Debian package")
        while header := source.read(60):
            require(header[58:] == b"`\n", "Corrupt ar header")
            size = int(header[48:58])
            if header[:16].rstrip(b" /").startswith(b"data.tar."):
                return tarfile.open(fileobj=io.BytesIO(source.read(size)), mode="r|*")
            source.seek(size + size % 2, 1)
    raise ValueError("Missing data.tar")


def unpack(root, files):
    links = {}
    for deb in files:
        with payload(deb) as package:
            for entry in package:
                name = entry.name.removeprefix("./")
                if entry.isdir() or not wanted(name):
                    continue
                path = root / name
                require(
                    ".." not in path.parts and not name.startswith("/"), "Unsafe member"
                )
                # Defer symlinks so no archive entry is ever written through one.
                path.parent.mkdir(parents=True, exist_ok=True)
                if entry.issym():
                    links[path] = entry.linkname
                else:
                    require(entry.isreg(), f"Unexpected file type {name}")
                    with path.open("wb") as output:
                        shutil.copyfileobj(package.extractfile(entry), output)
                    path.chmod(0o755 if entry.mode & 0o111 else 0o644)
    for path, dest in links.items():
        target = root / dest.lstrip("/") if dest.startswith("/") else path.parent / dest
        require(target.resolve().is_relative_to(root), "Escaping link")
        path.symlink_to(os.path.relpath(target, path.parent))
    for path, dest in [("lib", "usr/lib"), ("bin", "usr/bin"), ("usr/bin/sh", "dash")]:
        (root / path).symlink_to(dest)
    # Remove optional links to data deliberately omitted from this appliance.
    for path in links:
        if not path.exists():
            path.unlink()


def configure(root):
    for name in WRITABLE | {
        "proc",
        "run",
        "dev",
        "etc/ssl/certs",
        "home/dash/profile",
        "usr/lib/dash",
    }:
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / "etc/passwd").write_text(
        "root:x:0:0::/root:/bin/false\ndash:x:29988:29988::/home/dash:/bin/false\n"
    )
    (root / "etc/group").write_text("root:x:0:\ndash:x:29988:\n")
    (root / "etc/hosts").write_text("127.0.0.1 localhost\n")
    (root / "etc/nsswitch.conf").write_text(
        "passwd: files\ngroup: files\nhosts: files\n"
    )
    certs = sorted((root / "usr/share/ca-certificates/mozilla").glob("*.crt"))
    require(certs, "No CA bundle")
    (root / "etc/ssl/certs/ca-certificates.crt").write_bytes(
        b"".join(p.read_bytes() for p in certs)
    )
    for source, path in [
        ("init-machine-id", "usr/lib/dash/init-machine-id"),
        ("user.js", "home/dash/profile/user.js"),
        ("../audio/dash.pa", "etc/pulse/dash.pa"),
        ("../audio/99-dash.conf", "etc/pulse/client.conf.d/99-dash.conf"),
    ]:
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, root / path)
    subprocess.run(
        ["glib-compile-schemas", "--strict", str(root / "usr/share/glib-2.0/schemas")],
        check=True,
    )
    local = APP.parents[2] / ".local/bin/zig"
    zig = os.environ.get("ZIG", local if local.exists() else "zig")
    subprocess.run(
        [
            zig,
            "cc",
            "-target",
            "aarch64-linux-gnu.2.30",
            "-shared",
            "-fPIC",
            "-Os",
            "-s",
            "-Wall",
            "-Wextra",
            "-Werror",
            "utc.c",
            "-o",
            str(root / "usr/lib/utc.so"),
        ],
        check=True,
    )


def dependencies(path):
    data = path.read_bytes()
    require(
        data[:6] == b"\x7fELF\x02\x01" and struct.unpack_from("<H", data, 18)[0] == 183,
        f"Expected ARM64 ELF {path.name}",
    )
    pos = struct.unpack_from("<Q", data, 40)[0]
    stride, count = struct.unpack_from("<HH", data, 58)
    sections = [
        struct.unpack_from("<IIQQQQIIQQ", data, pos + i * stride) for i in range(count)
    ]
    for _, kind, _, _, start, length, table, _, _, size in sections:
        if kind == 6:  # SHT_DYNAMIC
            strings = sections[table][4]
            for at in range(start, start + length, size):
                tag, offset = struct.unpack_from("<QQ", data, at)
                if tag == 1:  # DT_NEEDED
                    begin = strings + offset
                    yield data[begin : data.index(b"\x00", begin)].decode()


def audit(root):
    require(
        not (root / "etc/machine-id").exists(), "Machine identity must be device-local"
    )
    require(not any((root / "dev/shm").iterdir()), "Shared memory must be empty")
    require(
        sorted(p.name for p in (root / "home/dash/profile").iterdir()) == ["user.js"],
        "Dirty profile",
    )
    libraries = {
        p.name: p for p in sorted((root / "usr/lib").rglob("*.so*")) if p.is_file()
    }
    todo = [root / name for name in BIN | {FIREFOX + "firefox-esr"}]
    todo += [
        libraries[name]
        for name in PULSE
        | {
            "libxul.so",
            "libpulse.so.0",
            "libavcodec.so.61",
            "libgtk-3.so.0",
            "libXtst.so.6",
            "libpulse-simple.so.0",
            "libnss3.so",
            "utc.so",
        }
    ]
    checked = set()
    while todo:
        path = todo.pop().resolve()
        if path in checked:
            continue
        checked.add(path)
        for needed in dependencies(path):
            require(needed in libraries, f"{path.name} needs {needed}")
            todo.append(libraries[needed])
    print(f"Checked {len(checked)} ARM64 ELF executables and libraries", flush=True)


def pack(root):
    archive = OUTPUT / "root.tgz"
    partial = OUTPUT / "root.tgz.part"
    with (
        partial.open("wb") as stream,
        gzip.GzipFile(
            filename="", mode="wb", fileobj=stream, compresslevel=2, mtime=0
        ) as zipped,
        tarfile.open(fileobj=zipped, mode="w|", format=tarfile.USTAR_FORMAT) as tar,
    ):
        for path in sorted(root.rglob("*")):
            name = path.relative_to(root).as_posix()
            member = tar.gettarinfo(str(path), name)
            require(
                member.isdir() or member.issym() or member.isreg(),
                "Invalid archive member",
            )
            home = name == "home/dash" or name.startswith("home/dash/")
            member.uid = member.gid = 29988 if home else 0
            member.uname = member.gname = ""
            member.mtime = 0
            if member.isdir():
                member.mode = 0o1777 if name in WRITABLE else (0o700 if home else 0o755)
            if member.isreg():
                member.mode = (
                    0o600 if home else (0o755 if member.mode & 0o111 else 0o644)
                )
                with path.open("rb") as f:
                    tar.addfile(member, f)
            else:
                tar.addfile(member)
    partial.replace(archive)
    checksum = digest(archive)
    (OUTPUT / "root.tgz.sha256").write_text(checksum + "  root.tgz\n")
    print(f"{archive}: {archive.stat().st_size} bytes, sha256 {checksum}")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--offline", action="store_true", help="Never fetch missing packages"
    )
    cli.add_argument(
        "--refresh",
        action="store_true",
        help="Update package pins from signed Debian metadata",
    )
    cli.add_argument(
        "--seed", type=Path, help="Optional directory containing package-name.deb files"
    )
    args = cli.parse_args()
    seed = args.seed.resolve() if args.seed else None
    os.chdir(APP)
    CACHE.mkdir(parents=True, exist_ok=True)
    if args.refresh:
        refresh(args.offline)
    files = packages(args.offline, seed)
    print(f"Verified {len(files)} Debian packages", flush=True)
    with tempfile.TemporaryDirectory(dir=OUTPUT.resolve()) as work:
        root = Path(work)
        unpack(root, files)
        configure(root)
        audit(root)
        pack(root)


if __name__ == "__main__":
    main()
