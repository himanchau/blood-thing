"""Pin Debian arm64 .debs from signed Releases. Never install a package on the host."""

import lzma
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path

CACHE = Path("out/cache")
LOCK = Path("packages.lock")
# Primary key fingerprints from debian-archive-keyring (Trixie automatic keys).
ARCHIVES = {
    "trixie": ("debian", "04B54C3CDCA79751B16BC6B5225629DF75B188BD"),
    "trixie-security": ("debian-security", "5E04A1E3223A19A20706E20F9904613D4CCE68C6"),
}
KEYRING = "/usr/share/keyrings/debian-archive-keyring.gpg"


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def download(url, dest):
    subprocess.run(
        [
            "curl",
            "-fsSL",
            "--retry",
            "2",
            "--max-time",
            "180",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "https://deb.debian.org/" + url,
            "-o",
            str(dest),
        ],
        check=True,
    )


def verify(release, fingerprint):
    cmd = ["gpgv", "--status-fd=1", "--keyring", KEYRING, "-"]
    if not (shutil.which("gpgv") and Path(KEYRING).is_file()):
        # A preinstalled, trusted Debian container, with no volume mounts or network.
        cmd = [
            "docker",
            "run",
            "--pull=never",
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--rm",
            "-i",
            os.environ.get("DASH_GPGV_IMAGE", "debian:trixie-slim"),
        ] + cmd
    status = subprocess.check_output(cmd, input=release).decode().splitlines()
    require(
        any(
            s.startswith("[GNUPG:] VALIDSIG ") and s.split()[-1] == fingerprint
            for s in status
        ),
        "Missing required Debian archive signature",
    )
    return (
        release.decode()
        .split("\n\n", 1)[1]
        .split("\n-----BEGIN PGP SIGNATURE-----", 1)[0]
    )


def index(suite, offline):
    archive, key = ARCHIVES[suite]
    directory = f"{archive}/dists/{suite}/"
    signed = CACHE / (suite + ".InRelease")
    packed = CACHE / (suite + ".xz")
    if not offline:
        download(directory + "InRelease", signed)
    text = verify(signed.read_bytes(), key)
    fields = dict(re.findall(r"^([\w-]+): (.*)$", text, re.MULTILINE))
    now = datetime.now(UTC)
    require(
        fields["Codename"] == suite
        and parsedate_to_datetime(fields["Date"]) <= now + timedelta(minutes=5),
        "Unexpected release name or date",
    )
    if "Valid-Until" in fields or suite.endswith("-security"):
        require(
            now < parsedate_to_datetime(fields["Valid-Until"]),
            "Expired release metadata",
        )
    match = re.search(
        r"^ ([a-f0-9]{64}) +([0-9]+) main/binary-arm64/Packages\.xz$", text, re.MULTILINE
    )
    require(match, "No SHA-256 for arm64 index")
    if not offline:
        download(directory + "main/binary-arm64/by-hash/SHA256/" + match[1], packed)
    require(
        packed.stat().st_size == int(match[2]) and digest(packed) == match[1],
        "Bad Debian index",
    )
    with lzma.open(packed, "rt", encoding="utf-8") as f:
        for record in f.read().strip().split("\n\n"):
            data = dict(re.findall(r"^([\w-]+): (.*)$", record, re.MULTILINE))
            if data["Architecture"] in ("arm64", "all"):
                yield (
                    data["Package"],
                    (data["Version"], data["SHA256"], archive + "/" + data["Filename"]),
                )


def refresh(offline):
    names = sorted({line.split()[0] for line in LOCK.read_text().splitlines()})
    pins = {}
    for suite in ARCHIVES:
        for name, values in index(suite, offline):
            if name in names:
                pins[name] = values
    content = "".join(" ".join((name, *pins[name])) + "\n" for name in names)
    tmp = CACHE / "packages.new"
    tmp.write_text(content)
    tmp.replace(LOCK)


def packages(offline, seed):
    def get(line):
        name, version, checksum, location = line.split()
        require(
            re.fullmatch(r"[a-z0-9.+-]+", name)
            and re.fullmatch(
                r"debian(-security)?/pool/(updates/)?main/[A-Za-z0-9./+_~-]+\.deb",
                location,
            )
            and ".." not in location
            and re.fullmatch(r"[0-9a-f]{64}", checksum),
            line,
        )
        dest = CACHE / (checksum + ".deb")
        if not dest.is_file():
            tmp = dest.with_suffix(".part")
            if seed and (seed / (name + ".deb")).is_file():
                shutil.copyfile(seed / (name + ".deb"), tmp)
            else:
                require(not offline, f"Offline cache missing {name} {version}")
                download(location, tmp)
            require(digest(tmp) == checksum, f"Wrong SHA-256 for {name}")
            tmp.replace(dest)
        require(digest(dest) == checksum, f"Wrong SHA-256 for {name}")
        return dest

    with ThreadPoolExecutor(6) as pool:
        return list(pool.map(get, LOCK.read_text().splitlines()))
