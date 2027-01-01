"""Install private, hash-pinned display dependencies only on request."""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
WIN = sys.platform == "win32"
OS = "win" if WIN else sys.platform
NODE_VERSION = "24.24.0"
NODE = {
    "darwin-arm64": "a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14",
    "darwin-x64": "584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272",
    "linux-arm64": "b6f6681e3560e4d61ffbcd6686e25640624276f4b6b28015647bbeee0fb9a5a8",
    "linux-x64": "dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937",
    "win-arm64": "e182bd1026a6811c5ef22d8380dcc0bbb78006f752ee911f830f9b418e0da22f",
    "win-x64": "97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc",
}
ADB = {
    "darwin": "df21339b9371fef9b19264404338dc686f59a88a1dce634b963da344909001d6",
    "linux": "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1",
    "win": "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d",
}


def available(name):
    filename = name + (".exe" if WIN else "")
    override = os.getenv("ADB") if name == "adb" else None
    local = LOCAL / ("platform-tools" if name == "adb" else "node") / filename
    for path in [override] if override else [local, shutil.which(filename)]:
        if not path:
            continue
        try:
            version = subprocess.check_output(
                [str(path), "version" if name == "adb" else "-v"],
                stderr=subprocess.DEVNULL,
                timeout=6,
                text=True,
            )
            if (name == "node" and int(version.lstrip("v").split(".")[0]) >= 22) or (
                name == "adb" and "Android Debug Bridge version" in version
            ):
                return str(Path(shutil.which(str(path)) or path).resolve())
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    if override:
        raise RuntimeError(
            "ADB points to an unusable executable. Correct it or unset ADB."
        )
    return None


def download(url, target, expected):
    print("Fetching", url.rsplit("/", 1)[-1], flush=True)
    h = hashlib.sha256()
    with (
        urllib.request.urlopen(
            urllib.request.Request(url, headers={"User-Agent": "blood-thing/0.1.0"}),
            timeout=45,
        ) as r,
        target.open("xb") as f,
    ):
        if not r.geturl().startswith("https://"):
            raise RuntimeError("Download requires HTTPS")
        while b := r.read(1024 * 1024):
            if f.tell() + len(b) > 110 * 1024**2:
                raise RuntimeError("Unexpected download size")
            h.update(b)
            f.write(b)
    if h.hexdigest() != expected:
        raise RuntimeError("Download failed its checksum. No executable was installed.")


def install_tool(name):
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "amd64": "x64", "x86_64": "x64"}.get(
        machine
    )
    key = f"{OS}-{arch}"
    if key not in NODE or (name == "adb" and key == "linux-arm64"):
        raise RuntimeError(
            f"Install {name} using your system package manager, then try again."
        )
    dest = LOCAL / ("node" if name == "node" else "platform-tools")
    if dest.exists():
        raise RuntimeError(f"Existing {dest} is incomplete. Move it aside and retry.")
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
        archive = Path(tmp) / "archive"
        out = Path(tmp) / "tools"
        out.mkdir()
        if name == "node":
            prefix = f"node-v{NODE_VERSION}-{key}"
            suffix = ".zip" if WIN else ".tar.gz"
            download(
                f"https://nodejs.org/dist/v{NODE_VERSION}/{prefix}{suffix}",
                archive,
                NODE[key],
            )
            members = ["node.exe" if WIN else "bin/node", "LICENSE"]
        else:
            prefix = "platform-tools"
            download(
                f"https://dl.google.com/android/repository/platform-tools_r37.0.3-{OS}.zip",
                archive,
                ADB[OS],
            )
            members = (
                ["adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"] if WIN else ["adb"]
            )
            members += ["NOTICE.txt", "source.properties"]
            if OS == "linux":
                members += ["lib64/libc++.so"]
        use_zip = name == "adb" or WIN
        with zipfile.ZipFile(archive) if use_zip else tarfile.open(archive) as pack:
            for item in members:
                target = out / item.removeprefix("bin/")
                target.parent.mkdir(exist_ok=True)
                path = prefix + "/" + item
                with (
                    pack.open(path) if use_zip else pack.extractfile(path) as source,
                    target.open("xb") as f,
                ):
                    shutil.copyfileobj(source, f)
                if target.name in ("node", "adb"):
                    target.chmod(0o700)
        out.rename(dest)
