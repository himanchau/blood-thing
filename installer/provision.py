"""Acquire the pinned USB tools and firmware. No persistent device writes."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / ".local" / "installer"
VENV = ROOT / ".venv"
PYTHON = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
TOOL = ROOT / "superbird-tool"
REPO = "https://github.com/ThingLabsOSS/superbird-tool.git"
REV = "da05fb49f7ebb2d0aebff128d3e197fd087d1709"
SETUPTOOLS = "84.2.1"
DEPS = {
    "pyusb": ("pyusb/pyusb", "3241c0e6a7debafd7597925e8403d9d3ea02ed93"),
    "pyamlboot": ("superna9999/pyamlboot", "d2857f4371bcdb7a90d885f24987e03b6d647a8a"),
}
TOOL_HASHES = {
    "superbird_tool.py": "36818bc0ffbe746ca315e296bd242d3ab81c7f75408480e0661a0dd41ff5785a",
    "superbird_device.py": "f03d6723793ab3562dff180312ad3bc59de2afdc3df2ff117c72fdf87dc450ed",
    "superbird_partitions.py": "9b2b76a4762f67766399f59e39b24c09bf61cf87e1986e914805d4b95f649400",
    "uboot_env.py": "e6971d9287f26868fcf801d71cbd187b12479348b04e2b76c5889be9c980a6d1",
    "stock_env.txt": "c624b7329c87aa22a24da5c321cb41d9ff28449812d4b554bf26c0edce43e918",
    "images/env_a.txt": "d39d9c8637bfc759033de746084443fdc20df46a83cfbd1b2c2f19987cf58b4d",
    "images/env_b.txt": "ab2596b3bbc12fdbded4d3d58cb2d802630a6243b546e9aece6114786187d1f8",
    "images/superbird.bl2.encrypted.bin": "d6aad144ea090e425a986dbd174a605d80d5768410ba4039e3d160497ca93049",
    "images/superbird.bootloader.img": "2635177c767228f3cf13ca0e286015b9eaf90c3263219cea4c155cd59cd8b75a",
    "images/superbird.initrd.img": "83114f18283d7fd6f83630ef965bf44a220f00c6205b9a1271c3c0c250909794",
    "images/superbird.kernel.img": "4746749fa87dbd1d3a448f8c5e28d21dcc563ba44eab6f27f48aa517119767a2",
}
ARCHIVE = ROOT / "thinglabs.zip"
URL = (
    "https://thingify.tools/files/blob/P3QZbZIDWnp5m_azQFQqP/"
    "Sn_vBLpPfJjic6DZtCj6k/iMktiQXVP4mC5lCe3WRQy?name=8.9.2-thinglabs_norndis.zip"
)
SIZE = 307241189
SHA256 = "b274ed2dbf4b16e587cf0d65ac99ff127270ee86f439207bc6e5498b5afa2125"
USB_ID = (0x1B8E, 0xC003)
NORMAL_ID = (0x18D1, 0x4E40)


class ProvisionError(Exception):
    pass


def check_hash(path, expected):
    if path.is_symlink() or not path.is_file():
        raise ProvisionError(f"Expected a regular file at {path}")
    with path.open("rb") as src:
        if hashlib.file_digest(src, "sha256").hexdigest() != expected:
            raise ProvisionError(
                f"SHA-256 mismatch for {path}. Move the file aside and retry."
            )


def verify_tool(directory):
    if directory.is_symlink() or not (directory / ".git").is_dir():
        raise ProvisionError("Missing toolkit checkout. Run provision.py setup.")
    result = subprocess.run(
        ["git", "-C", directory, "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    if result.stdout.strip() != REV:
        raise ProvisionError(
            "Unexpected superbird-tool revision. Move the checkout aside and rerun setup."
        )
    for name, expected in TOOL_HASHES.items():
        check_hash(directory / name, expected)


def verify_deps(venv):
    # Read metadata and source bytes without importing the USB libraries.
    sites = list(venv.glob("lib/python*/site-packages")) + list(
        venv.glob("Lib/site-packages")
    )
    if len(sites) != 1:
        raise ProvisionError(
            "Missing or ambiguous Python environment. Run provision.py setup."
        )
    packages = {d.name.lower(): d for d in importlib.metadata.distributions(path=sites)}
    if "setuptools" not in packages or packages["setuptools"].version != SETUPTOOLS:
        raise ProvisionError(
            "Unexpected setuptools version. Recreate the installer environment."
        )
    for name, (_, revision) in DEPS.items():
        dist = packages.get(name)
        info = json.loads(dist.read_text("direct_url.json") or "{}") if dist else {}
        if info.get("vcs_info", {}).get("commit_id") != revision:
            raise ProvisionError(
                f"Missing or changed {name} revision. Recreate the installer environment."
            )
    # Hash the installed Python sources, normalizing Git's Windows line endings.
    # PyUSB's _version.py is generated during the build by setuptools-scm.
    for module, expected in {
        "usb": "07a881a976bae9d1d60fa53c619eca590d7b8aae9fad5a2850d5798971e682bb",
        "pyamlboot": "5dfbc0a6994cab2885426dc088e319c5957ba1061f8f37875aa153ef4a9917d5",
    }.items():
        base = sites[0] / module
        digest = hashlib.sha256()
        for path in sorted(base.rglob("*.py"), key=lambda p: p.relative_to(base).parts):
            if path.name == "_version.py":
                continue
            digest.update(path.relative_to(base).as_posix().encode() + b"\0")
            digest.update(
                hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest()
            )
        if digest.hexdigest() != expected:
            raise ProvisionError(
                f"Changed {module} package. Recreate the installer environment."
            )


def verify():
    if not PYTHON.is_file():
        raise ProvisionError("Run python3 installer/provision.py setup first.")
    verify_tool(TOOL)
    verify_deps(VENV)


def setup():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if TOOL.is_symlink() or VENV.is_symlink():
        raise ProvisionError(
            "Expected local toolkit and Python directories, not symbolic links."
        )
    if not TOOL.exists():
        with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
            checkout = Path(tmp) / "checkout"
            subprocess.run(["git", "init", "-q", checkout], check=True)
            git = ["git", "-C", checkout, "-c", "core.autocrlf=false"]
            subprocess.run(git + ["fetch", "-q", "--depth=1", REPO, REV], check=True)
            subprocess.run(
                git + ["checkout", "-q", "--detach", "FETCH_HEAD"], check=True
            )
            verify_tool(checkout)
            checkout.rename(TOOL)
    verify_tool(TOOL)
    if not VENV.exists():
        subprocess.run([sys.executable, "-I", "-m", "venv", VENV], check=True)
        refs = [f"git+https://github.com/{repo}@{rev}" for repo, rev in DEPS.values()]
        subprocess.run(
            [
                PYTHON,
                "-I",
                "-m",
                "pip",
                "--isolated",
                "install",
                "--disable-pip-version-check",
                "--no-cache-dir",
                "--no-deps",
                f"setuptools=={SETUPTOOLS}",
                *refs,
            ],
            check=True,
        )
    verify()


def classify(devices):
    targets = [d for d in devices if (d.idVendor, d.idProduct) == USB_ID]
    if not targets:
        return "absent"
    if len(targets) != 1 or any(
        (d.idVendor, d.idProduct) == NORMAL_ID for d in devices
    ):
        return "ambiguous"
    return {"GX-CHIP": "bootrom", "M8-CHIP": "burn"}.get(
        targets[0].product, "ambiguous"
    )


def detect():
    import usb.core
    import usb.util

    try:
        devices = list(
            usb.core.find(
                find_all=True,
                custom_match=lambda d: (d.idVendor, d.idProduct) in (USB_ID, NORMAL_ID),
            )
        )
    except usb.core.NoBackendError as exc:
        raise ProvisionError(
            "Install libusb 1.0 for this Python architecture."
        ) from exc
    except usb.core.USBError as exc:
        raise ProvisionError(
            "Could not enumerate USB devices. Check libusb and device permissions."
        ) from exc
    try:
        return classify(devices)
    except (usb.core.USBError, ValueError):
        return "ambiguous"
    finally:
        for device in devices:
            usb.util.dispose_resources(device)


def prepare():
    if detect() != "bootrom":
        raise ProvisionError(
            "Expected one GX-CHIP. Connect only the target with presets 1 and 4 held."
        )
    # Temporary vendor mode only. The similarly named --enable_burn_mode is persistent.
    subprocess.run(
        [PYTHON, "-E", "-s", "-B", TOOL / "superbird_tool.py", "--burn_mode"],
        cwd=TOOL,
        check=True,
        timeout=90,
        stdout=sys.stderr,
    )
    if detect() != "burn":
        raise ProvisionError(
            "Expected one M8-CHIP after preparation. Stop before backup or flashing."
        )
    return "burn"


def verify_archive(path):
    if path.stat().st_size != SIZE:
        raise ProvisionError(
            f"Expected {SIZE} bytes in {path}. Move the invalid file aside and retry."
        )
    check_hash(path, SHA256)


def download():
    ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    if ARCHIVE.exists() or ARCHIVE.is_symlink():
        verify_archive(ARCHIVE)
        return
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:
        partial = Path(tmp) / "thinglabs.zip"
        with (
            urllib.request.urlopen(
                urllib.request.Request(
                    URL, headers={"User-Agent": "blood-thing/0.1.0"}
                ),
                timeout=60,
            ) as response,
            partial.open("xb") as out,
        ):
            if not response.geturl().startswith("https://"):
                raise ProvisionError("Firmware download requires HTTPS.")
            while chunk := response.read(1 << 20):
                if out.tell() + len(chunk) > SIZE:
                    raise ProvisionError(
                        "Firmware exceeds expected size. Download cancelled."
                    )
                out.write(chunk)
                if out.tell() // (32 << 20) > (out.tell() - len(chunk)) // (32 << 20):
                    print(f"  {out.tell() * 100 // SIZE}%", flush=True)
        verify_archive(partial)
        partial.replace(ARCHIVE)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command", choices=["setup", "verify", "detect", "prepare", "download"]
    )
    command = parser.parse_args().command
    if sys.version_info < (3, 11):  # noqa: UP036 - detect old host interpreters
        parser.error("Python 3.11 or newer is required")
    if command == "setup":
        setup()
    elif command == "download":
        download()
    else:
        verify()
        if command in ("detect", "prepare"):
            if Path(sys.prefix).resolve() != VENV.resolve():
                return subprocess.call(
                    [PYTHON, "-I", "-B", Path(__file__).resolve(), command]
                )
            print(detect() if command == "detect" else prepare())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ProvisionError, OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"Provisioning stopped. {error}")
