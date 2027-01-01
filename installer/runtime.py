"""Install private, hash-pinned display dependencies only on request."""

import hashlib
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
WIN = sys.platform == "win32"
OS = "win" if WIN else sys.platform
ADB = {
    "darwin": "df21339b9371fef9b19264404338dc686f59a88a1dce634b963da344909001d6",
    "linux": "214548146cadb2ca3508143d8a1d4be4c59de5bb837253e3ede89ed74cf450d1",
    "win": "89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d",
}


def available():
    """Resolve Android Platform Tools, honoring an explicit ADB override."""
    filename = "adb.exe" if WIN else "adb"
    override = os.getenv("ADB")
    local = LOCAL / "platform-tools" / filename
    for path in [override] if override else [local, shutil.which(filename)]:
        if not path:
            continue
        try:
            version = subprocess.check_output(
                [str(path), "version"],
                stderr=subprocess.DEVNULL,
                timeout=6,
                text=True,
            )
            if "Android Debug Bridge version" in version:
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


def install_tool():
    machine = platform.machine().lower()
    supported = machine in ("x86_64", "amd64") or (
        OS != "linux" and machine in ("arm64", "aarch64")
    )
    if OS not in ADB or not supported:
        raise RuntimeError(
            "Install adb using your system package manager, then try again."
        )
    dest = LOCAL / "platform-tools"
    if dest.exists():
        raise RuntimeError(f"Existing {dest} is incomplete. Move it aside and retry.")
    LOCAL.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
        archive = Path(tmp) / "archive"
        out = Path(tmp) / "tools"
        out.mkdir()
        download(
            f"https://dl.google.com/android/repository/platform-tools_r37.0.3-{OS}.zip",
            archive,
            ADB[OS],
        )
        members = ["adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll"] if WIN else ["adb"]
        members += ["NOTICE.txt", "source.properties"]
        if OS == "linux":
            members += ["lib64/libc++.so"]
        with zipfile.ZipFile(archive) as pack:
            for item in members:
                target = out / item
                target.parent.mkdir(exist_ok=True)
                with (
                    pack.open("platform-tools/" + item) as source,
                    target.open("xb") as f,
                ):
                    shutil.copyfileobj(source, f)
                if item == "adb":
                    target.chmod(0o700)
        out.rename(dest)
