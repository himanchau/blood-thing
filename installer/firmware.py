"""Verify, back up or recover one Superbird in USB burn mode."""

import argparse
import contextlib
import hashlib
import importlib.metadata
import os
import re
import secrets
import shutil
import struct
import sys
import tempfile
import types
import zipfile
import zlib
from pathlib import Path

REVISION = "da05fb49f7ebb2d0aebff128d3e197fd087d1709"
TOOL = {
    "superbird_tool.py": "36818bc0ffbe746ca315e296bd242d3ab81c7f75408480e0661a0dd41ff5785a",
    "superbird_device.py": "f03d6723793ab3562dff180312ad3bc59de2afdc3df2ff117c72fdf87dc450ed",
    "superbird_partitions.py": "9b2b76a4762f67766399f59e39b24c09bf61cf87e1986e914805d4b95f649400",
    "uboot_env.py": "e6971d9287f26868fcf801d71cbd187b12479348b04e2b76c5889be9c980a6d1",
}
ARCHIVE_SIZE = 307241189
ARCHIVE_SHA = "b274ed2dbf4b16e587cf0d65ac99ff127270ee86f439207bc6e5498b5afa2125"
# The bootloader is always last, even for recovery. Sizes are in 512-byte sectors.
SECTORS = {
    "fip_a": 8192,
    "fip_b": 8192,
    "logo": 16384,
    "dtbo_a": 8192,
    "dtbo_b": 8192,
    "vbmeta_a": 2048,
    "vbmeta_b": 2048,
    "boot_a": 32768,
    "boot_b": 32768,
    "misc": 16384,
    "system_a": 1056856,
    "system_b": 1056856,
    "settings": 524288,
    "data": 4476752,
    "env": 16384,
    "bootloader": 4096,
}
SIZES = {k: (v * 512,) for k, v in SECTORS.items()}
SIZES["data"] += (4378448 * 512,)
ALL = tuple(SIZES)
FLASH = tuple(k for k in ALL if k not in ("settings", "data"))
META = {"partitions/env.txt", "tool-revision", "python-dependencies.txt"}
EXTRA = {"identity", "readback.txt"}
# Recovery can begin with a torn write. Match a surviving image from either
# known state rather than relying on the writable filesystem UUIDs.
RELEASE_MARKERS = {
    "fip_a": "217096c4b3c3435756b8aadc28e80da7e14cc3aff28976fde5978e9964514250",
    "logo": "77a3d5d9aaf11261e30523d50b203dadacf3e24846b766f6c94d5b7b42f7f3c3",
}


class Failure(Exception):
    pass


def require(test, message):
    if not test:
        raise Failure(message)


def filename(k):
    return k + (
        ".ext2"
        if k.startswith("system_")
        else ".ext4"
        if k in ("data", "settings")
        else ".dump"
    )


def regular(path):
    require(
        not path.is_symlink() and path.is_file(),
        "Missing or unsafe input: " + path.name,
    )
    return path


def digest(path):
    h = hashlib.sha256()
    with regular(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def text(path):
    require(regular(path).stat().st_size <= 65536, "Unexpected metadata size")
    return path.read_text(encoding="ascii")


def inspect_image(k, path, release=False):
    require(regular(path).stat().st_size in SIZES[k], "Wrong partition size: " + k)
    with path.open("rb") as f:
        b = f.read(65536)
    if k.startswith("system_") or k in ("data", "settings"):
        require(b[1080:1082] == b"\x53\xef", "Bad filesystem: " + k)
    if k.startswith(("boot_", "vbmeta_")):
        require(
            b.startswith(b"ANDROID!" if k.startswith("boot_") else b"AVB0"),
            "Bad header: " + k,
        )
    if k == "bootloader":
        require(any(b) and b[:4] != b"\x01\0\0\0", "Unexpected bootloader format")
    if k == "env":
        require(
            len(b) == 65536 and zlib.crc32(b[4:]) == struct.unpack("<I", b[:4])[0],
            "Invalid environment CRC",
        )
        entries, end, _ = b[4:].partition(b"\0\0")
        require(end and b"\n" not in entries, "Malformed environment")
        raw = entries.replace(b"\0", b"\n") + b"\n"
        fields = dict(line.split(b"=", 1) for line in raw.splitlines())
        require(
            fields.get(b"active_slot") in (b"_a", b"_b")
            and {fields.get(b"display_width"), fields.get(b"display_height")}
            == {b"800", b"480"}
            and fields.get(b"firstboot") == (b"1" if release else b"0"),
            "Unexpected Superbird boot environment",
        )
        return raw


def extract(archive, dest):
    require(
        archive and regular(archive).stat().st_size == ARCHIVE_SIZE,
        "Expected the pinned Thing Labs 8.9.2 USB-only ZIP",
    )
    snapshot = dest / "release.zip"
    with archive.open("rb") as src, snapshot.open("xb") as out:
        shutil.copyfileobj(src, out, 1024 * 1024)
    require(digest(snapshot) == ARCHIVE_SHA, "Archive checksum mismatch")
    names = {filename(k) for k in FLASH} | {"env.txt"}
    with zipfile.ZipFile(snapshot) as z:
        require(
            len(z.infolist()) == len(names) and set(z.namelist()) == names,
            "Unexpected ZIP members",
        )
        for k in FLASH:
            name = filename(k)
            size = SIZES[k][0]
            extra = size if k == "bootloader" else 0
            require(
                z.getinfo(name).file_size == size + extra, "ZIP size mismatch: " + k
            )
            path = dest / name
            with z.open(name) as source, path.open("xb") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
            if extra:
                with path.open("r+b") as f:
                    f.seek(size)
                    require(not any(f.read()), "Invalid bootloader padding")
                    f.truncate(size)
            env = inspect_image(k, path, True)
            if k == "env":
                require(
                    z.getinfo("env.txt").file_size == len(env)
                    and z.read("env.txt") == env,
                    "ZIP environment mismatch",
                )


def attest(keys):
    return {k + " matches a second read from the device" for k in keys}


def verify(root):
    parts = root / "partitions"
    require(
        root.is_dir()
        and not root.is_symlink()
        and parts.is_dir()
        and not parts.is_symlink(),
        "Invalid backup directory",
    )
    manifest = {}
    for line in text(root / "SHA256SUMS").splitlines():
        value, sep, key = line.partition("  ")
        require(
            sep and re.fullmatch("[0-9a-f]{64}", value) and key not in manifest,
            "Bad backup manifest",
        )
        manifest[key] = value
    required = {"partitions/" + filename(k) for k in ALL} | META
    legacy = set(manifest) == required
    require(legacy or set(manifest) == required | EXTRA, "Incomplete backup manifest")
    require(
        not legacy or not os.path.lexists(root / "identity"),
        "Unverified device binding",
    )
    require(
        text(root / "tool-revision").strip() == REVISION, "Wrong backup tool revision"
    )
    lines = text(root / "readback.txt").splitlines()
    keys = FLASH if legacy else ALL
    require(
        len(lines) == len(keys) and set(lines) == attest(keys),
        "Missing second-read evidence",
    )
    if not legacy:
        require(
            re.fullmatch("[a-f0-9]{32} [a-f0-9]{64}\n", text(root / "identity")),
            "Bad device binding",
        )
    for k in ALL:
        env = inspect_image(k, parts / filename(k))
        if k == "env":
            require(
                regular(parts / "env.txt").stat().st_size == len(env)
                and (parts / "env.txt").read_bytes() == env,
                "Backup environment mismatch",
            )
    for key, value in manifest.items():
        require(digest(root / key) == value, "Checksum mismatch: " + key)
    return {k: manifest["partitions/" + filename(k)] for k in ALL}, legacy


def ask(prompt):
    require(sys.stdin.isatty() and sys.stdout.isatty(), "Interactive terminal required")
    return input(prompt).strip()


def label():
    value = ask(
        "Enter the unique physical label on this Car Thing (at least 6 characters): "
    )
    require(6 <= len(value) <= 128, "A unique label is required")
    return value


def binding(salt, value):
    return salt + " " + hashlib.sha256((salt + value).encode()).hexdigest() + "\n"


def read(dev, k, path):
    dev.guard()
    dev.dump(k, path)
    require(regular(path).stat().st_size in SIZES[k], "Incomplete read: " + k)
    return digest(path)


def backup(dev, root):
    require(
        not os.path.lexists(root), "Backup directory already exists. Choose a new path."
    )
    value = label()
    require(label() == value, "Physical labels did not match")
    root.mkdir(mode=0o700, parents=True)
    parts = root / "partitions"
    parts.mkdir()
    (root / "identity").write_text(binding(secrets.token_hex(16), value))
    (root / "tool-revision").write_text(REVISION + "\n")
    (root / "python-dependencies.txt").write_text(
        "".join(
            pkg + "==" + importlib.metadata.version(pkg) + "\n"
            for pkg in ("pyusb", "pyamlboot")
        )
    )
    checks = {}
    require(
        shutil.disk_usage(root).free
        > sum(max(v) for v in SIZES.values()) + max(SIZES["data"]),
        "Not enough storage for a double-read backup",
    )
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        for k in ALL:
            print("Reading twice:", k, flush=True)
            path = parts / filename(k)
            checks["partitions/" + path.name] = read(dev, k, path)
            env = inspect_image(k, path)
            if k == "env":
                (parts / "env.txt").write_bytes(env)
            second = Path(tmp) / filename(k)
            require(
                read(dev, k, second) == checks["partitions/" + path.name],
                "Second read mismatch: " + k,
            )
            second.unlink()
    (root / "readback.txt").write_text("\n".join(sorted(attest(ALL))) + "\n")
    for key in META | EXTRA:
        checks[key] = digest(root / key)
    with (root / "SHA256SUMS").open("x") as f:
        for key in sorted(checks):
            f.write(checks[key] + "  " + key + "\n")
    verify(root)


def address(device):
    require(
        device.bus is not None and device.address is not None, "No stable USB address"
    )
    return device.bus, device.address


def endpoint_of(find):
    devices = list(find(find_all=True, idVendor=0x1B8E, idProduct=0xC003))
    require(
        len(devices) == 1
        and devices[0].product == "M8-CHIP"
        and find(idVendor=0x18D1, idProduct=0x4E40) is None,
        "Connect exactly one Car Thing in USB burn mode",
    )
    return address(devices[0])


def connect(tool):
    # Load only the checked source bytes, not cached modules or other scripts
    # from a tool directory. Never execute anything in a backup.
    require(tool.name == "superbird_tool.py", "Pass --tool path/to/superbird_tool.py")
    sources = {}
    for name, value in TOOL.items():
        path = regular(tool.parent / name)
        sources[name] = path.read_bytes()
        require(
            hashlib.sha256(sources[name]).hexdigest() == value,
            "Unexpected tool revision: " + name,
        )
    import usb.core

    endpoint = endpoint_of(usb.core.find)
    for name in ("superbird_partitions", "superbird_device"):
        mod = types.ModuleType(name)
        mod.__file__ = str(tool.parent / (name + ".py"))
        sys.modules[name] = mod
        exec(compile(sources[name + ".py"], mod.__file__, "exec"), mod.__dict__)  # noqa: S102 - exact pinned bytes only

    class Pinned(mod.SuperbirdDevice):
        # The vendor tool prints a line every 64 KiB. Keep the useful
        # progress without logging paths, environment contents or raw USB data.
        progress = -1

        def print(self, message):
            if self.progress < 0 or "progress: " not in message:
                return
            match = re.search(r"progress: (\d+)%", message)
            if match and int(match[1]) // 10 > self.progress:
                self.progress = int(match[1]) // 10
                print(f" {self.progress * 10}%", file=sys.stderr, end="", flush=True)

        def _fast_reopen(self):
            raise Failure("Transfer interrupted. Will not reconnect automatically.")

        def validate_partition_size(self, k):
            # The upstream helper suppresses some amlmmc failures as timeouts.
            # Require explicit success at the last sector before accepting a size.
            for size in SIZES[k]:
                cmd = f"amlmmc read {k} {hex(self.ADDR_TMP)} {hex(size - 512)} 0x200"
                response = bytes(self.device.bulkCmd(cmd))
                if response.startswith(b"success"):
                    return size, self.PARTITIONS[k]["offset"]
                require(response.startswith(b"fail"), "Unknown partition size response")
            raise Failure("Cannot validate partition size: " + k)

    class Device:
        def __init__(self):
            self.target = Pinned()
            self.port = f"{endpoint[0]}-{endpoint[1]}"
            self.guard()

        def guard(self):
            require(
                endpoint_of(usb.core.find)
                == endpoint
                == address(self.target.device.dev),
                "USB endpoint changed",
            )

        def size(self, k):
            return self.target.validate_partition_size(k)[0]

        def transfer(self, method, k, path):
            self.target.progress = 0 if SIZES[k][0] >= 128 * 1024**2 else -1
            if self.target.progress == 0:
                print(
                    "  "
                    + ("Read" if method == self.target.dump_partition else "Write")
                    + " "
                    + k,
                    file=sys.stderr,
                    end="",
                    flush=True,
                )
            with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
                try:
                    method(k, str(path))
                except SystemExit:
                    raise Failure("Tool transfer failed: " + k) from None
                finally:
                    if self.target.progress >= 0:
                        print(file=sys.stderr)
                    self.target.progress = -1
            self.guard()

        def dump(self, k, path):
            self.transfer(self.target.dump_partition, k, path)

        def write(self, k, path):
            self.transfer(self.target.restore_partition, k, path)

    return Device()


def confirm(action, root, legacy, dev):
    token = digest(root / "SHA256SUMS")[:12].upper()
    print("Backup fingerprint:", token, "USB bus-address:", dev.port)
    print("Check the physical unit. The USB address is not a permanent device ID.")
    if action == "restore":
        print(
            "Restore replaces all 16 backed-up partitions, including personal data and settings."
        )
        if legacy:
            phrase = "SAME ORIGINAL CAR THING " + token
            print(
                "Legacy backup has no device label. Proceed ONLY if you independently know this is the original unit."
            )
            require(
                ask("Type " + phrase + " to attest: ") == phrase,
                "Identity not confirmed",
            )
        else:
            saved = text(root / "identity")
            require(
                binding(saved.split()[0], label()) == saved,
                "Wrong physical device label",
            )
    else:
        print(
            "Install Thing Labs 8.9.2 USB-only. First boot may erase settings and data."
        )
    print(
        "Boot components will be overwritten. Power loss or a failed write can prevent boot. Keep USB connected."
    )
    phrase = f"{action.upper()} {token} USB-{dev.port}"
    require(ask("Type " + phrase + " to write: ") == phrase, "Cancelled before writing")


def install(action, root, archive, tool):
    require(action in ("flash", "restore"), "Invalid action")
    original, legacy = verify(root)
    keys = FLASH if action == "flash" else ALL
    with tempfile.TemporaryDirectory(prefix="blood-thing-") as tmp:
        dest = Path(tmp)
        scratch = dest / "readback"
        if action == "flash":
            extract(archive, dest)
        else:
            # Never hand an original file to a tool that may transform it.
            for k in keys:
                name = filename(k)
                shutil.copyfile(root / "partitions" / name, dest / name)
                require(
                    digest(dest / name) == original[k], "Backup changed during staging"
                )
        expected = {k: digest(dest / filename(k)) for k in keys}
        require(
            shutil.disk_usage(dest).free > max(max(SIZES[k]) for k in ALL),
            "Not enough temporary space for readback",
        )
        dev = connect(tool)
        for k in ALL:
            dev.guard()
            require(
                dev.size(k) == (root / "partitions" / filename(k)).stat().st_size,
                "Storage layout mismatch: " + k,
            )
            if action == "flash":
                print("Comparing current device:", k, flush=True)
                require(
                    read(dev, k, scratch) == original[k],
                    "Not the backed-up device state: " + k,
                )
                scratch.unlink()
        if action == "restore":
            for k, release_hash in RELEASE_MARKERS.items():
                current = read(dev, k, scratch)
                scratch.unlink()
                if current in (original[k], release_hash):
                    break
            else:
                raise Failure("No matching original or Thing Labs firmware marker")
        dev.guard()
        confirm(action, root, legacy, dev)
        for k in keys:
            path = dest / filename(k)
            require(digest(path) == expected[k], "Staged image changed: " + k)
            dev.guard()
            require(dev.size(k) == path.stat().st_size, "Target size changed: " + k)
            print("Writing and reading back:", k, flush=True)
            dev.write(k, path)
            require(read(dev, k, scratch) == expected[k], "Readback mismatch: " + k)
            scratch.unlink()
            print("Verified:", k, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=["backup", "verify", "flash", "restore"])
    parser.add_argument("--backup", type=Path, required=True)
    parser.add_argument(
        "--tool",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / ".local/installer/superbird-tool/superbird_tool.py",
    )
    parser.add_argument("--archive", type=Path)
    a = parser.parse_args()
    if a.action == "flash" and not a.archive:
        parser.error("flash requires --archive ZIP")
    if a.archive and a.action not in ("verify", "flash"):
        parser.error("--archive applies to flash and verify only")
    os.umask(0o077)
    try:
        if a.action != "verify":
            require(
                sys.stdin.isatty() and sys.stdout.isatty(),
                "Interactive terminal required",
            )
        if a.action == "verify":
            _, legacy = verify(a.backup)
            print(
                "Verified backup of 16 partitions"
                + (" (legacy, no device binding)" if legacy else "")
            )
            if a.archive:
                with tempfile.TemporaryDirectory() as tmp:
                    extract(a.archive, Path(tmp))
                print("Verified the pinned archive and all 14 firmware images.")
            return 0
        elif a.action == "backup":
            require(
                not os.path.lexists(a.backup),
                "Backup path exists. Choose a new directory.",
            )
            backup(connect(a.tool), a.backup)
        else:
            install(a.action, a.backup, a.archive, a.tool)
    except (KeyboardInterrupt, Exception) as e:  # noqa: BLE001 - avoid leaking raw USB errors and private paths
        reason = str(e) if isinstance(e, Failure) else type(e).__name__
        print("Stopped:", reason, file=sys.stderr)
        if a.action in ("flash", "restore"):
            print(
                "If writing started, treat this device as incomplete. Keep it in burn mode for recovery.",
                file=sys.stderr,
            )
        return 1
    print(a.action.capitalize(), "verified.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
