# Boot on wall power

The native shell can start on the Car Thing itself. It loads the nine installed apps from local storage and reads the wheel, buttons and touchscreen without a computer. Agent cards, live adapters and development updates require a host connection. Stand-by shows uptime if the clock is unset. A connected bridge supplies local time.

## Install once

Use a trusted Car Thing running Thing Labs 8.9.2 USB-only. Follow the [setup guide](install.md) for stock firmware, drivers and pairing. Retain the original firmware backup. Keep power connected during setup. A failed system write can affect startup.

1. Connect by USB. Run `./install` and choose standalone startup, or use `./install standalone enable` on an already paired device. On Windows use `.\Install.cmd` in place of `./install`.
2. Review the warning and type **INSTALL**. Accept Bluetooth if you want the paired computer to connect wirelessly. The Mac helper needs Apple's Command Line Tools. Linux needs Python with RFCOMM. Windows support uses Winsock and still needs hardware testing.
3. Choose the native desktop for direct startup and select a symbol, or skip that step for compatibility mode. Wait for the read-only mount and file checks to finish. Run `./install standalone status`. Before restarting, **installed** and **stopped** are expected.
4. Disconnect from the computer and plug into a suitable USB wall charger with no buttons held. The native desktop opens the app grid first. Press preset 1 for Agents. Back opens Apps. Hold Back for 1.5 seconds to open Settings on the native desktop. In compatibility mode the original launcher can appear briefly and long-Back returns to it.

The installer does not reboot the device. It adds a single removable Supervisor file under `/etc/supervisor.d` on the active system partition. Installation and removal temporarily remount that partition writable. The existing launcher stays in place. Executables, a local catalog and versioned releases live under `/var/blood-thing` on the data partition. The service checks its files at startup. The current early launcher uses direct scanout. Other installs wait for Weston before opening the shell. In compatibility mode a shell failure returns to the original interface. On the native desktop the startup image remains visible if the shell cannot launch. Changing firmware slots or resetting the data volume can require a new installation.

## Choose a startup symbol

![Dial, Eyes, Pulse, Aperture, Loop and Beacon](startup-marks.png)

![Original Dial, Index and Twin](dial-options.png)

The installer offers these eight symbols and defaults to the [Dash face](dash-device.gif) after standalone setup. On an existing paired installation, update the app first if it predates Settings. Stop the companion and run `./install standalone stop`, then `./install standalone enable`. Choose a symbol interactively with `./install desktop enable` or pass a name or image path.

```sh
./install desktop enable --logo dash
./install desktop enable --logo eyes
./install desktop enable --logo ./my-screen.png
```

Use one command. The presets are `dial`, `eyes`, `pulse`, `aperture`, `loop`, `beacon`, `index`, `twin` and `dash`. For a custom splash export an 800 × 480 landscape PNG, 8-bit RGB without transparency, non-interlaced and under 2 MB. Keep the artwork centered. The installer handles panel rotation and conversion to RGB565. The SVG sources live in `installer/marks`. The Eyes preset blinks in the launcher header during the first 560 ms. You can use the grid immediately.

**Dash** uses the still face for the panel bitmap and Weston background. With the updated standalone app, Dash looks around and spins toward the header over the live grid. As he reaches the corner, the face fades into the two blinking `//` eyes. Input immediately skips the entrance and performs the requested action. The eyes glance five pixels in the physical direction of the dial and return to center, even if menu navigation is reversed. The header stays still between blinks and turns. Stand-by uses a larger face. Full-screen video stays clear. Choose `eyes` again to return to the original slashes.

Keep a verified private firmware backup. The desktop change needs USB and confirmation. The installer verifies the stock layout, saves the original logo partition under `/var/blood-thing`, replaces the startup bitmap and checksum, and reads the result back. The charger and recovery images remain intact. A separate Supervisor override skips Chromium, the phone client and the updater at boot. Weston uses the chosen PNG. Only the startup configuration requires a temporary writable system mount. An interrupted write could affect startup. Wait for the verification message before disconnecting. Power cycle after a desktop or logo change. An app-only restart can briefly reveal the background Weston cached at its own startup.

Choose Settings from the Apps menu or hold Back on the native desktop. The first row reports the actual transport. Choose Brightness, turn to pick Auto or a level from 10% to 100% and press again to save. Back cancels the change. Auto follows the ambient light sensor. Manual mode pauses the sensor service until you select Auto or exit. The displayed steps use a bounded, inverted PWM range. On this panel the raw maximum blanks the display. Auto shows an estimate from the driver. Press the other rows to cycle idle time, dial direction or the frame counter. These settings persist locally.

Microphone reports the Linux capture stream once per second while Settings is open. Idle means the device is closed, In use means a process has it open, and Unknown means the driver provided no recognized state. This is an indicator only. It does not mute hardware, grant microphone permission or record audio.

Restore Spotify shows the USB recovery command. The screen cannot trigger a firmware write.

## Faster USB startup

On a paired Thing Labs 8.9.2 USB-only unit with the native desktop enabled, run `./install usb-start enable`. This is optional. It changes a system startup script, so keep your verified firmware backup and leave power connected until verification completes. A failed write could affect USB access. The command checks the exact original script, stores a copy at `/var/blood-thing/vendor-usbgadget.sh`, parses the replacement on the device, swaps it atomically, verifies it and restores the read-only mount. It leaves the running USB connection alone.

On the next boot the script checks for both ADB data endpoints and a USB controller every 50 ms for up to 60 sleeps. A slow start still falls through to the original binding sequence. The native grid starts as soon as Weston is available to the supervised service. Bluetooth setup proceeds independently. The compatibility desktop retains its browser wait.

Check the installed script with `./install usb-start status`. Run `./install usb-start disable` before removing the desktop to restore the original USB wait. This setting is independent of app updates, artwork and desktop mode. Power cycle to apply a change.

## Early launcher

On a paired Thing Labs 8.9.2 USB-only device, install the current standalone release, enable the native desktop and enable faster USB startup first. Keep the USB cable connected and retain your verified backup. Run `./install early-start enable` and follow the confirmation prompt. This is optional. Changing system startup scripts can interrupt boot if a write fails.

The installer verifies the exact Weston script, saves a copy in `/var/blood-thing/vendor-S51Weston`, then briefly remounts the system writable. It installs a guard against duplicate Weston processes and `/etc/init.d/S09shift`. It checks the files and the read-only mount before returning. It never writes the boot environment or firmware slots.

With this release and the matching startup guard, Dash opens the Mali GPU directly through GBM and EGL, then presents frames to the LVDS panel through DRM/KMS. The vertex shaders rotate the landscape UI for the 480 × 800 panel. Weston, its desktop shell and its keyboard stay stopped. Supervisor adopts the early launcher, starts the radio and restores brightness.

When upgrading from the earlier early-launcher build, run `./install early-start enable` again after updating standalone. The previous guard still reports `EARLY`. After a reboot, `pidof weston` on the device should return no PID and the early log should include a grid swap. If the direct renderer fails, the service requests Weston for the rest of that boot. A rollback to an older standalone build also restores the Weston startup path. The original binaries remain installed for recovery.

The optional overlay benchmark and separate offscreen tools that expect a Wayland socket require a Weston session. Use the USB mirror to inspect a running direct session. Direct tests need exclusive ownership of the panel.

Power cycle after verification. Check `./install early-start status` for `EARLY`, `ORIGINAL` or `PARTIAL`. For a partial install, run `./install early-start disable` to restore the known scripts. Disable early startup before restoring the USB wait or removing the native desktop. If the installer finds an unknown file, it stops without overwriting it. See [firmware recovery](firmware.md) if the device can no longer start.

Use `node scripts/bench-boot.mjs --next` before a power cycle or `node scripts/bench-boot.mjs` to inspect the current boot. Both commands read the paired device over USB. They never initiate a reboot. [How to interpret the results](performance.md#launcher-cold-boot).

## Confirm a working startup

On this Thing Labs 8.9.2 USB-only device, each boot used one attempt from a seven-try counter. After seven unconfirmed starts it automatically selected system B. Dash was still installed on A. The radio and USB bridge cannot launch Dash if the other system is running.

After installing the current standalone release and native desktop, boot normally once. Verify that the grid responds to the dial. With USB power and your private firmware backup available, run the following before repeatedly restarting.

```sh
./install boot-record status
./install boot-record confirm
./install boot-record status
```

This is a separate opt-in boot metadata write. A failed write can require USB recovery. The installer copies the 8 MiB `misc` partition to a private directory under `~/blood-thing-backups`, verifies it, then asks before confirming the working system. It requires the tested layout, a valid live checksum, system A running, B still available, the correct supervised executable, three input devices and a grid swap during the current process. It updates the 32-byte record and checks the entire partition. It never switches slots or rewrites either system image.

A single confirmation did not persist on our unit. The next boot began with six attempts and the success flag cleared again. After confirmation, the verified service therefore repeats the health check on the device after each successful native start. No paired computer is needed. An unhealthy boot leaves the fallback mechanism intact. Allow time for Supervisor to start and the checks to complete before removing power. Check for `confirmed 1` on A and `Boot checks enabled` in status.

Use `./install boot-record disable` to remove automatic confirmation. This does not change the current boot record. Repeated unconfirmed boots can again lead to B. Check the setting after a rollback to an older release. If a different system is already running, stop rebooting. The tool refuses to confirm an inactive system. Keep your backups and see [recovery](firmware.md).

## Quiet boot

This optional change made the largest difference to early Linux startup on the test device. The serial console was printing a large backlog. Linux's [quiet argument](https://docs.kernel.org/admin-guide/kernel-parameters.html) limits what is printed to the console during boot. USB and Bluetooth still work. The [measurements](performance.md#launcher-cold-boot) exclude power-on and bootloader time.

Enable the [early launcher](#early-launcher) first. Use only the supported USB firmware with a verified private firmware backup. Keep USB power connected until the readback finishes. Run `./install quiet-boot status` to see the saved setting and the running kernel setting. Then run `./install quiet-boot enable`. After verification, power cycle normally and check status again.

The installer saves private copies of the 8 MiB boot environment before and after the change under `~/blood-thing-backups`. It checks the firmware tool, environment checksum, boot argument layout and readbacks. It asks for explicit confirmation before using the firmware's environment tool to append `quiet`. The tool rewrites boot settings and a failed write can prevent startup. No bootloader code or boot images are replaced. If verification fails, keep power connected and inspect the backup before restarting.

Run `./install quiet-boot disable` to restore the original arguments and power cycle after verification. Restore this before disabling early startup or removing Dash. Restoring the startup scripts alone leaves this independent setting in place.

## Connect the companion

Run `./install start` on the paired computer. For automatic launch after desktop login, use `./install autoboot enable` with USB connected. The display works independently of that login item. Allow Bluetooth access when prompted by your operating system. The bridge keeps USB usable while negotiating Bluetooth. After the wireless session authenticates, it takes priority. If the radio link fails, the shell clears private host state and returns to the local catalog. A connected USB cable can carry the next session.

Use `npm run native:dev` from a [development checkout](native.md) to attach a live Blood host and watch app changes, or start the Blood host separately for the portable build. The command sends catalog changes to RAM. Persist a new local catalog by reviewing the public catalog entries, rebuilding with `npm run build:bundle` and reinstalling via `./install standalone enable`. Dial changes and host messages are never saved as part of this update.

## Manage and recover

Run these commands over the original trusted USB connection. Before updating app files or replacing the key, stop any host watcher and use `./install standalone stop`. Use `./install autoboot disable` if you registered one.

| Command | Effect |
| --- | --- |
| `./install early-start status` | Check the early launcher hooks |
| `./install early-start disable` | Remove the early hook and restore the original Weston script |
| `./install desktop status` | Report native or compatibility startup |
| `./install desktop disable` | Restore the original startup images and service defaults before rollback or uninstall |
| `./install standalone stop` | Stop the shell and radio for maintenance |
| `./install standalone start` | Start an installed service without rebooting |
| `./install standalone status` | Check startup registration, running service, key presence and local host marker |
| `./install standalone enable` | Install or update the packaged native app |
| `./install standalone rollback` | Switch to the previous local release if present |
| `./install bluetooth enable` | Replace the key and pair this computer for the next launch |
| `./install bluetooth disable` | Remove the wireless key and keep USB support |
| `./install standalone disable` | Remove the boot entry, verified app releases and pairing key |

Power cycle to apply startup changes. Disabling the desktop keeps the standalone app in compatibility mode. To return to the Thing Labs launcher, also stop and disable standalone. To restore factory firmware and saved data, run `./install restore` with the verified personal backup. This overwrites the device. [Firmware recovery](firmware.md) is a separate operation. For wireless troubleshooting, see the [radio guide](radio.md). A local session never grants a wireless shell or ADB access.

## Validation status

The preview was installed on one Car Thing. Supervisor parsed the entry, the root mount returned to read-only, and all installed files matched their digests. The native app rendered offscreen, the Bluetooth listener opened and a USB attachment carried a catalog and heartbeat to a test socket on that device. The automated tests cover offline startup, Back, timed disconnects, authenticated TLS, takeover, fallback and simulated mount failures. Cold boot on a wall charger was confirmed on that device. An encrypted Bluetooth ping and reply and a USB-to-Bluetooth handoff were verified on macOS.
