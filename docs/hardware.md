# Connecting hardware and services

The default server listens on the IPv4 loopback interface. The optional LAN preview disables live adapters and uses a separate in-memory state. Run live adapters only on a trusted computer. Local processes can reach that interface. Keep the server private. Third-party apps run with the host user's permissions. Review their code before installing.

## Physical controls

- A programmable USB encoder or Bluetooth remote in keyboard mode can send F13 and F14 for left and right, F15 for press, F16 to save a moment, and F17 to open Video. A foot pedal can use the same keys. The display page must have keyboard focus.
- Map other keyboard codes in `keys` in the configuration. Supported values include `left`, `right`, `press`, `hold`, `save`, `back`, `menu` and any installed app ID. Avoid ordinary typing keys and OS shortcuts.
- The idle screen appears after 90 seconds. Set `idleSeconds` to 0 to disable it. Turning the dial wakes the previous app. The Blood host keeps the most recent 48 Stand-by bookmarks in memory until restart.

## Agents

For Ghostty and agent usage counters, see the [Agents guide](relay.md). [Video](video.md) shares a Mac Picture in Picture window or plays a queued clip.

From a project directory in **Apple Terminal**, start each agent in a separate tab with one of these commands. Substitute the local checkout path.

```sh
python3 -I -B /path/to/blood-thing/apps/agents/agent.py codex
python3 -I -B /path/to/blood-thing/apps/agents/agent.py claude
python3 -I -B /path/to/blood-thing/apps/agents/agent.py opencode
```

Only installed CLI tools work. The wrapper records the terminal device, child process ID, CLI name and project folder name under `.local/sessions/`. The next refresh lists the registered sessions. Pressing the dial asks Terminal to focus a tab by TTY. macOS may request Automation permission. Closing the CLI unregisters it. The wrapper cannot inspect existing desktop conversations, read agent progress or transfer context. There is no background transcript scraping.

## Live controls

Enable only the adapters you want in the environment that starts the server. Restart after configuration changes. The preview runs without them.

- `BLOOD_THING_MAC=1` enables Switcher, system volume, mute and Now Playing. Switcher reads running application names, process identities and icons. Tap an icon or pause the dial for 200 ms to switch. Dash checks the process identity before focusing the app. Volume changes require explicit input.
- `BLOOD_THING_SPOTIFY=1` controls the Spotify desktop app through JavaScript for Automation. After signing in on the Mac, press to open Spotify and resume its queue. The Mac app fetches cover images from Spotify’s image servers, downsamples them to 144 × 144 RGB565 textures and sends them to the device. The library shows the selected cover and its neighbors. A gray tile holds each image’s place while it loads or if no art is available. Long titles scroll at a fixed font size. macOS may request Automation permission. The host does not download, bundle or stream songs.

## Car Thing bring-up

For native graphics, start with the [native USB guide](native.md). The following options use the embedded browser.

### Full deck on Thing Labs 8.9.2

This is a host-assisted display. Blood and the MCP queue run on the Mac. The Car Thing runs its embedded browser and sends input over a private USB tunnel. No LAN server is needed.

With a trusted Car Thing already running the USB-only Thing Labs 8.9.2 firmware, connect it directly and wait until the ADB state is **device**. From the paired checkout, run the following.

```sh
./install ready
# In a second terminal if ready started the host
./install deck
```

The full deck requires the Thing Labs ADB service, Chromium and supervisorctl. It checks the system version, uploads a small launcher to temporary storage, checks its SHA-256 digest and uses a bind mount over the default index page. It then restarts the device browser. The original index file stays intact. A power cycle clears the mount. Keep the terminal running to reconnect the same device after unplugging. Ctrl+C stops the bridge. Power cycling while the bridge is stopped brings back the installed firmware's default webapp.

For a previously paired Mac, **Start.command** uses the serial in the ignored file `.local/paired-device`. Remove that file to return the launcher to discovery only. The read-only discovery command remains `./install ready`. These browser commands leave firmware alone. The separate [guided installer](install.md) includes firmware operations.

The first screen is Inbox. Turn to highlight an option, press to send it, or tap an option then Send. Back opens Apps. The four preset keys follow the configuration. Run `./blood_thing question` in a second terminal to test the trip from the MCP server to the screen and back. The full bridge forwards the screen's app events as well as inbox events. Only pair devices you trust. A device using the tunnel can interact with any live adapters you have enabled on the host. The agent submission endpoint is never forwarded.

[Renderer options](../renderer/README.md) · [Device benchmarks and experimental native rendering](performance.md)

### Discovery and inbox-only mode

1. Connect the device directly to your Mac using a USB data cable. Leave its buttons alone during normal startup.
2. For discovery, run `./install ready` in the project directory. The launcher builds the host, starts it on loopback if needed, lists Mac USB product names and checks ADB device states. Leave the terminal running if it started the host. It does not send shell commands to the device.
3. If there is no ADB device, try a known data cable and another port. Record what the screen shows and whether the Mac sees a new USB product. If USB works but ADB is unavailable, identify the firmware and available browser before selecting a deployment path. See the [installer guide](install.md) for stock firmware. If ADB is unavailable on your computer, install [Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools) or set `ADB` to its executable. The launcher also checks `.local/platform-tools/adb`.
4. Only for a trusted Car Thing with authorized ADB, run `./install usb` in a second terminal after pairing it. The script reads CPU, display and input information, then requests a temporary ADB reverse mapping of port 8177 without replacing an existing mapping. It does not change boot settings, stop device processes or install apps. On Ctrl+C it attempts to remove its mapping.
5. On firmware with a configurable browser, load `http://127.0.0.1:8177/` **on the device**. The bridge serves only the inbox page, its script and the inbox read/answer route. Any app on a connected, trusted device with access to the tunnel could read the front card or answer it. Keep the device private. If reverse mapping or the browser is unavailable, stop and inspect the firmware. Spotify firmware does not provide this browser setup by default.
6. Run `./blood_thing question` on the Mac. Try a single detent each way, then press. Confirm the selected label in the terminal. The compact client accepts horizontal or vertical wheel events, arrows, Enter and touch. Buttons 1–4 highlight choices and Backspace resets the highlight. These are provisional mappings. Check the actual device events before relying on them.

For an offline rehearsal, `./install panel` starts the same compact page on the Mac at loopback port 8177 without ADB. Stop it before starting the USB bridge. The compact screen is inbox-only. The full USB bridge converts container units to pixels for the 800 × 480 screen.
