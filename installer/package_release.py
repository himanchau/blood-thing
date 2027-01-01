"""Create a reproducible source + portable build ZIP from a reviewed file list."""

import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = ROOT / "installer/release-files.txt"


def offline_readme(data: bytes) -> bytes:
    """Strip one optional film block and allow repackaging the extracted README."""
    start, end = b"<!-- repo-only -->", b"<!-- /repo-only -->"
    if start not in data and end not in data:
        return data
    if data.count(start) != 1 or data.count(end) != 1 or data.index(end) < data.index(start):
        raise ValueError("Expected one balanced repo-only block in README.md")
    return data.partition(start)[0] + data.partition(end)[2].lstrip(b"\r\n")


def package():
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    path = out / "blood-thing-preview.zip"
    filelist = FILES.read_text().splitlines()
    if filelist != sorted(set(filelist)):
        raise ValueError("Release list must be sorted and unique")
    with zipfile.ZipFile(path.with_suffix(".partial"), "w") as archive:
        for name in filelist:
            member = Path(name)
            source = ROOT / member
            parts = tuple(part.casefold() for part in member.parts)
            if (
                member.is_absolute()
                or member.as_posix() != name
                or "\\" in name
                or source.resolve() != source
                or not source.is_relative_to(ROOT)
                or not source.is_file()
                or parts[0] in ("launch", "experiments", "dist", "backups", "blood-thing-backups")
                or name.casefold() in ("docs/preview.gif", "docs/shift-hero.jpg", "docs/dash-hero.jpg")
                or any(
                    s in (".local", ".git", ".github", "..", "node_modules", ".blood")
                    or s.startswith(".env")
                    or s in ("adbkey", "adbkey.pub", "radio.json", "paired-device")
                    for s in parts
                )
                or source.suffix.lower() in (
                    ".zip", ".dump", ".ext2", ".ext4", ".log", ".env",
                    ".img", ".pem", ".key", ".mp4", ".mkv", ".mov", ".wav",
                )
                or source.stat().st_size > 2 * 1024 * 1024
            ):
                raise ValueError(f"Unsafe release member {name}")
            entry = zipfile.ZipInfo("blood-thing/" + name)
            entry.create_system = 3
            entry.external_attr = (
                0o100755 if name in ("install", "system/boot/capture.sh", "system/boot/wasm-ld") or name.endswith(".command") else 0o100644
            ) << 16
            data = source.read_bytes()
            archive.writestr(
                entry,
                offline_readme(data) if name == "README.md" else data,
                compress_type=zipfile.ZIP_DEFLATED,
                compresslevel=9,
            )
    path.with_suffix(".partial").replace(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_text(
        sha + "  " + path.name + "\n", encoding="ascii"
    )
    print(f"Packaged {len(filelist)} files in {path.name} · SHA-256 {sha}")


if __name__ == "__main__":
    package()
