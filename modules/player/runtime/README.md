# Private ARM64 player runtime

This experimental root filesystem runs the browser under the device's ARM64 kernel. It is separate from the 32-bit Dash desktop and from the firmware. The builder never connects to the device or runs Debian maintainer scripts.

## Build

Use Python 3.11 or later with lzma, curl, Zig and GLib's `glib-compile-schemas` on a little-endian host. Set `ZIG` to the compiler path if needed. The build also reads the two private PulseAudio configuration files in `../audio/`. From this directory run

```sh
python3 -B build.py
(cd out && shasum -a 256 -c root.tgz.sha256)
```

The output is `out/root.tgz`, a gzip-compressed USTAR archive with no enclosing directory. The complete package cache, build tree and output stay under ignored `out/`. Allow roughly 1 GiB of scratch space. The builder uses fixed archive timestamps, modes, owners and ordering. Use the same Zig, GLib, Python and compression libraries to reproduce the exact bytes.

Only the packages named in `packages.lock` are fetched, over HTTPS from Debian. Every row pins the package name, version, SHA-256 and Debian archive path. All downloaded and cached packages are checked before extraction. The file is an explicit appliance manifest, not an apt resolver. Refreshing it requires reviewing dependencies again. Old versions may disappear from a mirror. A missing package or incorrect checksum stops the build.

```sh
# Rebuild without a network using the verified package cache.
python3 -B build.py --offline

# Or seed the cache from files named PACKAGE.deb. These are checked too.
python3 -B build.py --offline --seed /path/to/debs
```

## Refresh package pins

Run `python3 -B build.py --refresh` to update all pinned versions using the Debian 13 trixie and trixie-security arm64 indices. This requires a trusted Debian `gpgv` installation and the Debian archive keyring, or a locally cached, trusted Debian image containing them. The Docker fallback uses `debian:trixie-slim` by default, with no network or host mounts. Set `DASH_GPGV_IMAGE` to select a different local Debian image. No image is pulled automatically.

The updater requires valid signatures from the respective trixie archive signing keys, checks the release codename, timestamp, security expiry and SHA-256 of each arm64 index, then writes pins for the selected binary packages. `--refresh --offline` rechecks cached metadata while still valid. Keep the lock file under review and out of the generated archive. Never commit the repository indices, caches or runtime binaries. Review upstream licensing and corresponding-source requirements separately before distributing any assembled binaries.

## Contents and checks

The root includes Firefox ESR, Xvfb, XKB data, DejaVu fonts, GTK schemas, CA certificates, libavcodec 61, the private PulseAudio pipe sink and Unix socket, and `/usr/lib/utc.so`. The shim reads `DASH_CLOCK_OFFSET` in the browser process. It only adjusts realtime reads. It does not change the system clock or monotonic timers. The single fresh browser profile contains only `user.js`, configured for the paired preview's loopback transport on port 3129. No login state, cookies, saved sessions, machine identity, audio devices or personal data are copied from a host.

The builder checks ARM64 ELF headers and shared library dependencies reachable from the browser, X server, PulseAudio modules and codec entry points. For an independent offline test, run `sh smoke.sh` using an ARM64 Docker engine and the same trusted Debian image. This extracts the archive in a temporary container, verifies the loader and preload paths, checks permissions as UID 29988 and tests machine ID initialization. It does not start Firefox or validate playback on real hardware.

## Launcher contract

Only the player launcher should extract this archive. Use a new private staging directory with an empty `root` child. Never unpack into the system root or reuse a browser profile. On the target the staging sequence is

```sh
mkdir root
tar xmzf root.tgz -C root
sh root/usr/lib/dash/init-machine-id root
```

The initializer runs outside the chroot, drawing one fresh ID from the kernel per installation. The archive supplies a real, empty `/dev/shm` directory on the private filesystem. The launcher must preserve the write and sticky bits of that directory, `/var/lib/xkb`, both temporary directories and the X11 socket directories. It must also preserve numeric ownership of `/home/dash` and its contents by UID and GID 29988. The receiver isolates its mounts, drops privileges and launches Firefox against a local page. Remove the complete private tree after shutdown.
