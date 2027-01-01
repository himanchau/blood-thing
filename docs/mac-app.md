# Dash for Apple silicon

The native preview runs on Apple silicon with macOS 15 or newer. It includes the Blood host, agent provider, menu, device bridge, USB client, Bluetooth transport and mirror. It needs no checkout, Python, Node.js or Blood compiler to run. Local builds are ad hoc signed and have not been notarized.

## Connect an existing display

1. Quit any earlier Dash Bridge app and stop terminal bridges running on this Mac. Drag Dash from the DMG to Applications and open it.
2. Connect the Car Thing normally with a USB data cable. Wait for the grid, check the last four characters of its USB identity, then choose **Trust & Connect**. This verifies the active install without taking over its display.
3. Press preset 1 and turn the wheel. The menu bar icon shows connection status and lets you restart the bridge or forget the local pairing.

The app uses an existing Android Debug Bridge (ADB) installation when available. Otherwise it tries its built-in USB client for an existing Dash installation. That client recognizes the Superbird interface and allows only a fixed verification, attachment and read-only viewer protocol. It rejects authentication challenges and unfamiliar devices. This path has passed simulated USB tests and awaits a physical check.

Use **Device → USB Compatibility** to install the pinned Google Platform Tools after reviewing the terms. This is the fallback if direct USB fails and is required for first-time installation, pairing a new Bluetooth key, and using Mirror alongside an active USB session. Quit conflicting USB tools before connecting. The original USB preview used this compatibility path.

## Agents and controls

Dash reads supported local Codex, Claude Code and OpenCode sessions on the Mac running the bridge. For Codex, start a local CLI or desktop turn. Dash reads recent unarchived threads from the highest numbered local `~/.codex/state_*.sqlite` using read-only SQLite, then checks the local session logs for activity and usage. Only the eight most recently updated matches in the last day appear. A thread running on a different computer stays there by default.

Optional **Share Local Agents** creates a private link for one session or all recent sessions. Open **Link Another Mac** on the receiving Mac. Both Macs must be on the same private IPv4 subnet and permit local network access. The sender listens on TCP port 41745 only while enabled. A recipient with the file can read filtered project names, branches, activity and counters. The link excludes session titles, prompts, responses and remote actions. Keep it private, delete transfer copies after pairing, and use **Stop Sharing** on the source to invalidate it. The listener stays off on normal startup. **Unlink Mac** removes the receiving configuration. Archived or expired threads leave the list.

For MCP, use the installed executable `/Applications/Dash.app/Contents/MacOS/dash-host` with arguments `mcp` and the agent name. Open Dash and connect the display first. The live host uses loopback port 8174. macOS may ask for Automation or Accessibility access when using app switching and media controls.

- **Device → Pair Bluetooth** imports an existing private local pairing or sets a new key with explicit confirmation over USB. A new key disconnects other Bluetooth clients and restarts the display service. Keep the cable connected. **Prefer USB** overrides radio preference.
- **Open Mirror** requires the data cable. [Video](video.md) uses the bundled media-control helper. Press preset 2 and click the wheel to play or pause the Mac player.
- Pairing and settings files live in the private `~/Library/Application Support/Dash` folder. Never include that folder or a link file in a report or release.

## Spotify and Switcher

Sign into Spotify Desktop once and allow Automation if macOS asks. On preset 4, Dash opens the player while music is playing. Press Back from scrub mode to browse the library. When paused or stopped, the library opens first. Turn to browse, click to play, and hold on a recent or favorite to add or remove it. In the player, turn to scrub, click to pause or resume, and hold to change dial modes.

To link your account, choose **Connect Spotify…** on the connected Dash panel or **Dash → Spotify → Connect Spotify…** from the menu bar. Personal API access requires a Premium app owner. The preview uses a public client ID for your own app. A shared public release would need [Spotify approval](https://developer.spotify.com/personal/documentation/web-api/concepts/access-tiers).

A [Spotify Soloist key](https://developer.spotify.com/personal/documentation/soloist/concepts/authentication) is for a separate Spotify Connect player. Dash uses Spotify Desktop for playback and a Web API client ID for your library. Never paste a Soloist key into the Client ID field.

1. In the [Spotify developer dashboard](https://developer.spotify.com/dashboard), create a personal Web API app or edit an existing one. Register the exact [desktop redirect URI](https://developer.spotify.com/personal/documentation/web-api/concepts/redirect_uri) `org.blood-thing.dash.spotify://callback`.
2. Paste the public **Client ID** into Dash, then sign in to Spotify in the browser. Keep your client secret private. Dash uses [PKCE](https://developer.spotify.com/personal/documentation/web-api/concepts/authorization-code-pkce-flow) and asks for read-only access to recent tracks, saved songs, private playlists and collaborative playlists.
3. Wait for Dash to confirm the counts for recent tracks, liked tracks and playlists. A successful browser login alone doesn’t confirm that Dash received the callback. Open preset 4, then press Back if the player is open. Turn the dial to **Recently Played**, **Liked Songs** or **Playlists**. Click to enter a list, then turn and click to play in Spotify Desktop. Back returns to the selected category.

Dash reads the latest 50 plays and up to 250 saved songs and 250 playlists, skipping duplicates and unavailable items. It checks for updates on launch and every 15 minutes. After installing a new locally signed preview, choose **Spotify → Sync Library Now** once to resume updates. Dash can show the cached library in the meantime.

The sync command may ask for permission to use the Spotify sign-in saved by Dash. This request is for one Keychain item. You can cancel and keep using playback controls. Automatic refreshes pause when approval is needed. Leave and reopen a list to see changes. The Mac stores the refresh token in Keychain and a separate metadata cache in `spotify-account.json`. Snapshots expire after 24 hours. **Disconnect Spotify** clears the local connection and account cache. You can also revoke access on [Spotify’s apps page](https://www.spotify.com/account/apps/).

Use **Spotify → Add Spotify Favorite…** in the Dash menu to pin a track, album or playlist from a Spotify share link. Dash stores up to 32 favorites and 24 recent tracks in `spotify-library.json` inside Application Support/Dash. Recent tracks come from Spotify playback notifications while connected and the track shown when opening the library. When connected, local pins follow the three account categories. Otherwise Dash shows pins followed by local recents. This is a local list on this Mac, separate from Spotify account history and Liked Songs. To reset it, quit Dash and remove that JSON file.

On preset 3, Switcher shows up to two centered rows of seven items per page. Turn clockwise to move right and down to the next row. Tap an app to focus it or turn the wheel and pause for 200 ms. Earlier displays send taps as dial movements and use the same delay. A new gesture or leaving Switcher cancels pending focus. The volume tile always needs an explicit selection.

## Installation and recovery limits

On a fresh, supported Thing Labs 8.9.2 USB installation, USB Compatibility can offer a separate first-time **standalone** installation. Keep your full firmware backup. Before staging the app, the installer verifies an additional snapshot of the active system partition, runs the offscreen GPU check and verifies the ARM files. Adding one Supervisor configuration temporarily remounts the system writable and may affect startup if interrupted. No automatic reboot, desktop customization or firmware flashing occurs. This first-install flow has only been tested with fixtures.

**Device → Verify Firmware Backup** checks an existing full backup without writing to the device. See the [native recovery tools](../system/recovery/README.md) for the underlying checks and limitations. Stock firmware backup over USB, flashing, full restore and advanced desktop customization still use the [portable installer](install.md) and Python.

## Build and test

Use a Mac with Apple silicon, Blood 0.0.28, Apple Command Line Tools, pkg-config and the project's Zig cross compiler. Set `ZIG` to an absolute path if it is outside `.local/bin`. The OpenSSL build uses the pinned source archive and targets macOS 15. The script outputs its build location on stdout.

```sh
blood pkg fetch
export OPENSSL_PREFIX="$(sh bridge/bluetooth/prepare.sh)"
sh macos/build.sh
sh macos/test-app.sh
sh macos/test-standalone.sh
sh system/recovery/test.sh
python3 -I -B tests/test_native_agents.py
python3 -I -B bridge/usb/test_usb.py
python3 -I -B bridge/bluetooth/test_radio.py
node --test bridge/native/test.mjs bridge/share/test.mjs
```

The first build downloads pinned sources for media-control, its MediaRemoteAdapter framework, FFmpeg and libvpx. The DMG includes the video codec sources and rebuild instructions in **Video Sources**. The build writes `dist/Dash-arm64.dmg` and a matching SHA-256 file. The tests use simulated devices and local fixtures. The separate source ZIP contains the build scripts, with no Mac binaries or credentials.
