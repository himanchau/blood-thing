# Set up Dash

For an Apple silicon Mac running macOS 15 or newer, see the [native Dash app](mac-app.md). The instructions below cover the portable installer.

**Developer preview.** Use a Spotify Car Thing, its USB data cable and a computer. Extract the entire ZIP before launching. Keep the folder in a private location you control. The desktop watcher remembers this path.

| Platform | Open |
| --- | --- |
| macOS | Double-click **Install.command** or run `./install` in Terminal |
| Windows | Double-click **Install.cmd** or run `.\Install.cmd` in PowerShell |
| Linux | Run `./install` from the extracted directory |

Install [Python 3.11 or newer](https://www.python.org/downloads/) first. On macOS and Linux the launcher can also use an existing uv installation. The wizard offers a local copy of Android Platform Tools if missing. It checks the pinned download digests. Platform Tools requires accepting [Google's terms](https://developer.android.com/studio/terms). To use your existing ADB, set `ADB` to its full path.

For wireless operation, use [Python 3.13+ with TLS-PSK support](radio.md#runtime-contract). USB works with Python 3.11+. If you previously installed the Node login helper, [refresh it once](autoboot.md#setup).

## Choose the right path

**Moving a working Dash to another Mac?** Connect over USB with no buttons held. Once the launcher appears, run `BLOOD_THING_TRANSPORT=usb ./install start` in the new checkout and confirm trust. Setup verifies the running release and connects to it without changing the device. Leave the terminal open. This command gives the cable priority if your first Mac is still connected over Bluetooth. Pairing files and Bluetooth keys stay local to each computer. For live agents and media, follow the [Mac menu bar instructions](#mac-menu-bar).

**Already running Thing Labs 8.9.2 with USB debugging?** Connect normally, let it finish starting, and open the installer. Confirm the pairing. It checks the firmware version and renders each sample app offscreen before saving the pairing. If the installer cannot see a running device, choose **2** to retry after checking the cable and drivers. Do not choose the stock firmware option to fix an ADB connection.

**Still on Spotify firmware?** Read the [operating system requirements](requirements.md) and [recovery guide](firmware.md) before proceeding. Allow 10 GiB of free space. You need Git, libusb, a working Python environment with venv and pip, and access to the USB device. A firmware change can erase data or leave the device unable to boot. The new write and restore paths have passed fixture tests only. Use a spare unit for hardware validation before broad use.

1. Keep the computer awake and plugged into power. Close other flashing tools and disconnect other Car Things and Amlogic devices. Use a direct USB data cable.
2. Open the installer and choose **1**. The tool downloads [Thing Labs 8.9.2 USB only](https://thingify.tools/firmware/P3QZbZIDWnp5m_azQFQqP/Sn_vBLpPfJjic6DZtCj6k) and checks its SHA-256 against the copy previously used by the project.
3. When prompted, hold **presets 1 and 4** while plugging in. Release when the display stays black. Confirm the physical unit. The installer prepares the temporary USB transfer mode.
4. Enter a unique physical label twice. Retain it with your recovery instructions. Two reads of every supported partition must agree. Keep a private copy of the whole backup folder on a second drive. It contains personal data. Never share it in an issue.
5. After the current device matches the verified backup, the installer displays a device-specific confirmation phrase. Press Return without typing it to cancel. Once writing begins, do not unplug, suspend the computer or close the installer. Every write is checked using a new read.
6. Only after successful verification, reconnect normally without pressing any buttons. The wizard waits for Thing Labs, checks the apps and offers pairing and [wall-power startup](standalone.md).

After the native desktop boots successfully, [check the boot record](standalone.md#confirm-a-working-startup) before repeated restarts. On our unit seven unconfirmed starts led to the fallback system. The [early launcher](standalone.md#early-launcher) and [quiet boot](standalone.md#quiet-boot) are separate, optional speed improvements.

## Mac menu bar

After standalone pairing, open **Bridge.command** or run `sh scripts/menu.sh` on macOS 14 or later with Apple’s Command Line Tools installed. This builds and opens `~/Applications/Dash Bridge.app`. Reopen **Dash Bridge** from Spotlight. Keep the project folder in place. The app uses the Python and ADB paths from setup. Quit and rerun **Bridge.command** after changing those tools. Remove the old app first if you move the project.

- Hover over the **//** icon or click it to see **Connected via Bluetooth**, **Connected via USB** or **Waiting for Car Thing**. macOS may request Bluetooth or Automation access. If needed, allow Bluetooth for Dash Bridge and choose **Restart Bridge**.
- **Open Mirror** starts a [read-only view](video.md) of the paired screen over USB. **Show Mirror** brings an existing window forward.
- For live agents and media, install [Blood and its dependencies](../README.md#start-the-browser-simulator) and run `blood build` before opening the app. If no Blood host is running, Dash Bridge starts the local build with agent telemetry, Ghostty, Mac and Spotify controls enabled. An existing host keeps its settings.
- If a terminal or login item already runs the bridge, the menu follows that connection. Quitting leaves independently started processes running. Opening the app does not change [login settings](autoboot.md).

## Everyday use

The bundled display runs without Blood, Clang or Zig installed. To use MCP or opt-in live adapters, start the [Blood host](../README.md#start-the-browser-simulator). To change the sample apps, use the [development build](native.md#development-build) and [SDK](../sdk/README.md). JSON changes reload during a running portable session.

Press **1** for Agents. Press Back to open the menu. Turn the dial and press to select. Hold Back for 1.5 seconds to open Settings on the native desktop or exit in compatibility mode. With [standalone startup](standalone.md), a USB wall charger is enough to run the local deck. The optional desktop login item starts the companion. A paired Bluetooth link takes priority over USB.

## Commands

Use `.\Install.cmd` in place of `./install` on Windows. Run from the extracted folder. Paths with spaces should be quoted.

| Command | Purpose |
| --- | --- |
| `./install doctor` | Inspect tools, pairing, ARM bundle and running USB device without changing the display |
| `./install start` | Start the portable shell on Thing Labs without offering a flash |
| `./install standalone enable` | Install the [standalone shell](standalone.md) for wall power and optionally provision Bluetooth |
| `./install desktop enable` | Choose [startup artwork](standalone.md#choose-a-startup-symbol) and disable the original UI at boot |
| `./install boot-record status` | Check remaining boot attempts and automatic confirmation |
| `./install boot-record confirm` | [Back up and confirm healthy native boots](standalone.md#confirm-a-working-startup) on the tested A layout |
| `./install boot-record disable` | Turn off future confirmations |
| `./install usb-start enable` | [Replace the fixed USB startup delay](standalone.md#faster-usb-startup) after native setup |
| `./install early-start enable` | [Start the grid during device discovery](standalone.md#early-launcher) after faster USB setup |
| `./install quiet-boot enable` | [Back up boot settings and reduce serial logging](standalone.md#quiet-boot) |
| `./install quiet-boot disable` | Restore the original kernel arguments |
| `./install early-start disable` | Restore regular Weston and Supervisor startup |
| `./install usb-start disable` | Restore the original wait before removing the desktop |
| `./install desktop disable` | Restore the original boot graphics and service defaults |
| `./install standalone status` | Check the on-device installation over USB |
| `./install standalone disable` | Remove startup files and the device key |
| `./install bluetooth enable` | Provision or rotate the [Bluetooth key](radio.md) over USB |
| `./install bluetooth disable` | Remove the Bluetooth key |
| `./install autoboot enable` | Register automatic launch for the paired device and current user |
| `./install autoboot status` | Check registration |
| `./install autoboot disable` | Remove the registration before moving or deleting this folder |
| `./install backup` | Create a new private folder under `~/blood-thing-backups/` and back up the current firmware |
| `./install verify` | Choose a backup and verify it offline |
| `./install flash --backup "path"` | Install from an existing backup only if the device still matches every partition |
| `./install restore` | Choose an original backup and restore it with typed confirmation |

The `backup` command accepts `--backup` with a **new** folder. For verify or restore, pass `--backup` with an existing folder. Use `--archive` with setup, verify or flash for an already downloaded USB-only ZIP. The same checksum and partition checks apply.

## If something goes wrong

- **Failed before writing** — correct the reported issue and start again. An incomplete backup never counts as verified. Do not discard your original.
- **Interrupted write or readback failure** — leave the device in burn mode if possible. Keep the backup. Follow [recovery](firmware.md#recovery-after-an-install-or-interruption). Run `./install restore` on the original unit. Never make a new backup over the good one.
- **Successful flash, no display** — check USB data and driver access with `./install doctor`, then use `./install start`. Avoid a second flash.
- **Removing Dash** — disable desktop auto-launch. If enabled, run `./install quiet-boot disable`, `./install boot-record disable` and `./install early-start disable`. Then restore the USB wait with `./install usb-start disable` if enabled, run `./install desktop disable` if enabled, then `./install standalone stop`. Run `./install standalone disable` if installed and unplug. Deleting the extracted folder removes the local tools. The installed Thing Labs firmware remains. Returning to the original firmware is a separate, destructive restore.

## Release checks

Run `npm run test:installer` for simulated installs and recovery, then `npm run test:radio`, `npm test` and `npm run test:native`. Maintainers can rebuild the ARM payload using `npm run build:bundle` with the [native toolchain](native.md) and public sample configuration. Review the sample catalog and `installer/release-files.txt`. Run `npm run release:zip` for a reproducible archive and SHA-256 file in `dist/`. The ZIP includes the app source, the prebuilt ARM bundle, setup guides and third-party notices. The launch video and animated teaser stay in the repository. The packager removes the section between the two `repo-only` comments in the root README so every setup link works in the extracted folder. Third-party firmware, the flashing toolkit, host binaries, device pairings, backups and downloaded tools stay outside the ZIP.
