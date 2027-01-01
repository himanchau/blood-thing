# Native recovery tools

Build on macOS with Blood 0.0.28 and Apple Command Line Tools. Run these commands in `system/recovery`. The tools use Blood for the partition layout, evidence, image and boot rules. The macOS adapter uses CommonCrypto for streaming SHA-256 and POSIX file descriptors for bounded reads. They have no Python or Node runtime dependency.

```sh
sh build.sh
.local/dash-verify --backup "$BACKUP"
.local/dash-verify --misc "$SAVED_MISC_DUMP"
```

Use an existing private backup from the [firmware workflow](../../docs/firmware.md). The two checks operate on separate inputs.

- `--backup` checks all 16 partition files, their lengths and SHA-256 hashes, image headers, the environment CRC and matching text, the tool revision and second-read evidence. It accepts the current 21-entry format and flags 19-entry legacy backups that lack a label binding. The verifier never treats a manifest entry as a filesystem path. It rejects duplicate entries, extra entries and missing entries.
- `--misc` inspects an 8 MiB saved boot-record dump from the supported 8.9.2 slot A layout. It accepts a confirmed A or one to six tries left with an untouched B. It does not change the image.

Checksums detect accidental damage. They cannot establish provenance if someone replaced both a backup and its manifest. A valid label record also cannot prove that a connected device is the same physical unit. Keep trusted copies outside the repository.

## Compare an independent readback and save a second copy

```sh
.local/dash-copy --backup "$BACKUP" --readback "$SECOND_READ_PARTITIONS" --output "$NEW_DIRECTORY"
```

Supply an existing bound backup and a directory of independently acquired raw images using the same names as `$BACKUP/partitions`. The tool refuses to compare an image to the same inode. It cannot distinguish an independent acquisition from a duplicate file. The operator must establish the source of both sets.

Choose a new directory inside a private, writable parent outside both input trees. The copy preserves the original label binding, manifests and evidence. It reads each image in 1 MiB chunks, checks the second input byte for byte, syncs the staged private files, re-verifies the resulting backup and publishes it with an exclusive rename. An interruption may leave a private `.dash-partial-*` directory. Never treat that directory as a finished backup.

Use the existing installer for original USB capture, archive extraction, flashing and recovery. These local-file tools never communicate with a USB device.

## ARM helpers

`sh build-arm.sh` also cross-compiles the two ARM helpers. Set `ZIG` to the absolute Zig executable if unavailable under `../../.local/bin`. Outputs stay in `.local`. Building does not install or run them on hardware.

- `dash-release-link` replaces a single staged symlink via atomic rename. The installer must verify the release contents and hold its existing service lock. The helper checks the inherited lock, working directory, owner and mode, old target and proposed target. It can operate only on `current` and `previous`. Exit 1 indicates refusal before a rename. Exit 2 indicates uncertain durability or readback after a rename. Always recheck both links before another action.
- `dash-healthy` is a candidate for the existing opt-in boot confirmation hook. It requires the existing marker, slot A, the known block device, the desktop lock, a matching Supervisor service and a single managed display with three distinct inputs and a current grid frame. It also supports the adopted early launcher. The build verifies the canonical image against the pinned SHA-256 and generates all seven admissible live records with Blood. At runtime, the helper checks every byte against this layout twice and bounds any write to the 32-byte A/B record. A short write, sync failure or failed readback triggers a verified rollback attempt. Exit 0 indicates success, 1 refusal, 2 verified rollback and 3 an uncertain result requiring recovery.

Both helpers remain experimental. Host-side synthetic fixtures and ARM cross-compilation do not establish hardware safety. The default recovery workflow remains available separately.

## Offline tests

Run `sh test.sh`. This creates temporary sparse files with the full partition lengths and exercises the verifier, private copy, malformed inputs, symlink rejection, atomic upgrades and rollback. Boot tests use a synthetic process tree and an ordinary temporary file with injected write and sync failures. No hardware, firmware download or personal backup is needed.
