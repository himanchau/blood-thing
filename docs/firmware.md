# Firmware backup and recovery

Use this only with your own Spotify Car Thing. Installing Thing Labs changes both boot slots, boot components and the boot environment. First boot can reset data and settings. Recovery overwrites current data and settings. A backup cannot guarantee a bootable device after a failed flash.

## Before connecting

Use the project installer to prepare the pinned tools and USB-only release. The engine expects one Car Thing already in **USB burn mode** (`M8-CHIP`). It does not enter burn mode, download anything, reboot or configure the dashboard. Use a reliable USB data cable and keep the host awake and powered. Do not run other USB tools against the device during a transfer.

Keep backups on private local storage outside the repository. They contain personal information. Allow at least 10 GiB free for the backup and temporary files. New backup directories must not already exist. Choose a unique physical label on the unit, such as its printed serial, and retain it for recovery.

## Run from the project root

The commands below show the underlying steps for macOS and Linux. On Windows use the provisioned Python at `.local/installer/.venv/Scripts/python.exe`. The installer normally handles these steps.

```sh
PY=.local/installer/.venv/bin/python
BACKUP="$HOME/Car-Thing-private/original"
ZIP=.local/installer/thinglabs.zip
"$PY" -I -B installer/firmware.py backup --backup "$BACKUP"
"$PY" -I -B installer/firmware.py verify --backup "$BACKUP" --archive "$ZIP"
```

Backup reads all 16 supported partitions twice, including settings and data. The reserved area and zero-length cache are excluded. The tool stores a salted digest of the physical label, boot environment text, partition images and checksums. Keep a separate trusted copy of the entire directory. The checksums detect corruption. Someone able to replace both files and checksums can create a different valid-looking backup.

`verify` works offline. Omit `--archive` to verify only the backup. The ZIP check accepts the pinned 307,241,189-byte Thing Labs 8.9.2 USB-only archive with SHA-256 `b274ed2dbf4b16e587cf0d65ac99ff127270ee86f439207bc6e5498b5afa2125`. The USB commands default to `.local/installer/superbird-tool/superbird_tool.py`. A custom `--tool` must match the pinned sources.

## Install

Proceed only after successful verification and while the original unit remains in burn mode.

```sh
"$PY" -I -B installer/firmware.py flash --backup "$BACKUP" --archive "$ZIP"
```

The engine stages the images privately and compares all 16 current partition hashes to the backup. A mismatch stops the install. Check the physical unit before typing the terminal confirmation. The phrase includes the backup fingerprint and current USB bus and address. Each of the 14 images is read back and checked immediately after writing. The bootloader is last. Only its first 2 MiB are written after verifying that the trailing 2 MiB are zero. The engine writes the checked binary environment directly.

## Recovery after an install or interruption

If a write or readback fails, assume a partial installation. Keep the device in burn mode when possible. If the transport is lost, use the installer to prepare the original unit again. Verify the original backup and restore from it. Never make a replacement backup over your original.

```sh
"$PY" -I -B installer/firmware.py verify --backup "$BACKUP"
"$PY" -I -B installer/firmware.py restore --backup "$BACKUP"
```

Restore stages copies of all 16 images, checks the storage layout, asks for the same physical label and requires a final typed confirmation. It rewrites all 16 partitions with readback checks. At least one of the current FIP A or logo partitions must match either the original backup or the pinned release. This allows recovery when one partition has a partial write. No automatic reconnect occurs during writing.

**Physical identity matters.** The burn endpoint has no verified permanent hardware identifier. Filesystem UUIDs can change on first boot. A USB address only helps detect a connection change during a session. Legacy backups from the earlier verified workflow contain 19 checksums and second-read attestations for the 14 firmware partitions. They have no physical label record. The engine requires a separate same-unit attestation for legacy recovery. If you cannot independently identify the original unit, stop.

These commands require a live terminal for confirmation. There is no unattended write option. The offline tests use synthetic images and an in-memory device.

```sh
python3 -B -m unittest installer.test_firmware
```
