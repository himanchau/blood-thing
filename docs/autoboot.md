# Launch the companion after computer login

This optional desktop login item launches the bridge for a [standalone Car Thing](standalone.md) over Bluetooth or USB. It can also launch a temporary USB deck if standalone mode is absent. The standalone shell starts independently on wall power.

## Setup

When upgrading from the Node-based watcher, run `./install autoboot disable` and then `./install autoboot enable` once to update the saved login command.

Keep the release folder, Python 3.11+ and Android Platform Tools in stable locations. Use the installer option or run these commands from the project root. Replace `SERIAL` with the USB serial from `adb devices`. Enable captures the absolute paths to Python, the watcher and ADB. Set `ADB` to an absolute path if Platform Tools is outside the release and your PATH.

```sh
python3 -I -B installer/autoboot.py enable SERIAL
python3 -I -B installer/autoboot.py status SERIAL
python3 -I -B installer/autoboot.py disable SERIAL
```

Enable starts the watcher for this login and registers it for later logins. Status reports whether the per-user registration exists. Disable stops automatic sessions and removes the registration. Disable before moving or deleting the release or replacing Python or ADB at another path, then enable again from the new location. No administrator privileges are needed.

| Host | Per-user registration |
| --- | --- |
| macOS | A LaunchAgent in `~/Library/LaunchAgents` |
| Linux | A systemd user service in `~/.config/systemd/user` |
| Windows | A command file in the current user's Startup folder |

The filename starts with `org.blood-thing.usb.` followed by a device-specific suffix. Registration stores the serial and executable paths locally. Install only from a trusted release folder that other users cannot edit.

## Exiting or developing

On the native desktop, long-Back opens Settings. Use `./install standalone stop` over USB for maintenance. For temporary sessions, hold Back for 1.5 seconds to leave the deck. It will stay closed until the watcher sees the device disconnect and reconnect. Wait a few seconds before plugging it back in. The watcher also pauses if another shell already has control or if startup fails three times. Use the [manual launch instructions](native.md) to see startup diagnostics.

Running `npm run native:dev -- SERIAL` from a development checkout requests a handover through a local user socket or named pipe. The automatic session releases its controls and closes before the manual session starts. A second client cannot evict a manual owner. If an older client lacks this handover support, close it with Back first. Offscreen checks never request a handover.

The watcher uses the prebuilt release with `BLOOD_THING_BUNDLE=1`. It verifies device compatibility through the normal native launcher, uploads a temporary runtime and connects to a running local Blood host when available. The watcher does not enable live adapters, install an ADB service, or add a network listener.
