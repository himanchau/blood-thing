# Dash · Booting Blood as Linux PID 1

This experiment has two entry points. The VM boots a minimal test initramfs and powers the guest off when done. The hardware test runs a separate supervisor binary under the existing init process. Never flash the VM image or its /init to a Car Thing.

## Reproduce

From this folder on the development Mac with Docker, Clang, Python 3, Blood 0.0.28 and the repo’s local Zig toolchain (or set `ZIG` to an absolute executable path), run the following commands.

```sh
docker build -t dash-arm-lab:local vm
sh build.sh
sh test.sh
```

Building the container downloads a Debian ARM Linux kernel and QEMU. Each guest runs without networking, a host disk, USB forwarding or real device credentials. See `out/results/` for each cpio image and serial log. The uncompressed archive excludes the kernel. Elapsed times in emulator logs are unrelated to Car Thing startup.

## What runs

1. QEMU boots Debian's 32-bit ARM multiprocessor kernel on a virtual Cortex-A15. Linux starts `/init` directly from RAM.
2. `src/init.blood` checks its PID and the lab marker. It mounts proc, sysfs, devtmpfs and tmpfs, starts `/bin/dash`, waits for the child and limits restarts. It powers off the VM after a successful run or a terminal failure.
3. `src/probe.blood` checks the mounted filesystems and runs the actual Snake state machine from `apps/snake/renderer` with synthetic input. It checks the head position after a clockwise turn and confirms the pause state. There is no display renderer in this test.
4. `verify.py` checks both ELF files for static ARM linkage and compares the entire sequence of Dash messages for four independent boots. A successful normal boot, recovery after a one-time exit, two retries for a missing executable and a failed mount all have distinct expected results.

## Testing a paired Car Thing

Verify a current backup before testing. Use the same checkout as the paired installer and a trusted USB connection. After a successful build and VM test, run `python3 -I -B device.py --offscreen` from this folder. The script uses the paired ADB connection and a temporary directory in RAM. ADB on the supported image runs as root. Do not use untrusted binaries.

The hardware kernel lacks PID namespaces. The first check runs the static Blood supervisor and Snake probe in a chroot with an empty run directory, injects one failure and checks that the restarted app passes. The second launches the verified ARM desktop in offscreen mode using the current system’s loader, GPU libraries and drivers. It checks nine app frames and five shell frames. Local captures go to `out/device/`. Temporary device files are removed on exit.

The linker checks that neither hardware program includes the VM’s mount or shutdown calls. The hardware path has no flash, reboot or boot-registration step. It does not replace the system’s PID 1 or take over the display.

### Rendering from a separate root filesystem

Run `python3 -I -B device.py --isolated` to repeat the reference render and check a second set of frames from a temporary root in RAM. The script copies the installed loader, required libraries and fonts locally on the unit. It exposes the Mali and DRM devices, null and urandom. A private mount namespace shares only the Weston socket with the original filesystem. The script refuses shared scratch mounts and checks every frame against its reference using SHA-256. The chroot is a dependency test for trusted code, not a security sandbox.

On the test unit, the temporary tree occupied 32,180 KiB before captures. All 14 frames matched. Without the Wayland socket or without the DRM node, EGL initialization failed. The test worked without mounting procfs or sysfs in the new root. The probe does not ship any copied firmware libraries or fonts. It still uses the running Linux kernel, the installed Mali driver and the existing Weston process.

## Implementation boundaries

Blood owns startup and supervision. `arm.S` supplies process entry, Linux EABI calls and trap instructions. The small compiler adapter captures Blood's 32-bit LLVM IR before Wasm instruction selection. It bypasses the Wasm-specific export and host transition wrappers for two no-argument entry points. Clang emits ARM instructions, and Zig supplies the linker and a division helper for the Snake probe. Neither executable requires libc, Node, a Wasm engine or a shell. This adapter is for this allocation-free subset and is tied to the compiler version.

This proves an independent first userspace process. It does not implement a bootloader, a kernel, hardware drivers, the real graphical desktop, device recovery or production shutdown handling. The next hardware tasks are to start a compositor independently, bring up input and radio, and verify recovery before considering a bootable image. Retain the working firmware and recovery path.
