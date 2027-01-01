# Dash for Spotify Car Thing

**Your coding agents, on a dial.**

Dash is an open-source desktop that turns a Spotify Car Thing into a second screen for OpenCode, OpenAI Codex and Claude Code. Turn the wheel to check a task, branch or context window. Click to answer an agent’s question without leaving your editor.

<!-- repo-only -->

[![Red characters fall around Dash and the Stand-by clock. A button wakes the device and the dial answers a Codex question.](docs/preview.gif)](docs/blood-thing.mp4)

**[▶ Watch the one-minute demo](docs/blood-thing.mp4)** · [Developer preview releases](https://github.com/himanchau/blood-thing/releases)

See the dial answer Codex at 0:04, the [benchmarks](docs/performance.md) at 0:18 and the hardware shortcuts at 0:38. The film combines Bloodshot footage, a 3D model and native screen captures with staged data.

Open this repo in your coding agent and try the closing prompt.

> use [`sdk/SKILL.md`](sdk/SKILL.md) to start building

<!-- /repo-only -->

[Install](#install-on-car-thing) · [Try the simulator](#start-the-browser-simulator) · [Explore the apps](#apps) · [Build an app](#build-an-app)

**Developer preview 0.1.0** · [MIT](LICENSE) · [Roadmap](ROADMAP.md) · [Contribute](CONTRIBUTING.md)

## What do I need?

- **Just curious?** [Try the browser simulator](#start-the-browser-simulator) with sample sessions. You can explore the dial and buttons without hardware or an account.
- **Have an old Car Thing?** Dash runs on the original Spotify Car Thing (Superbird) with Thing Labs 8.9.2. [Check the USB and backup requirements](docs/requirements.md) before flashing. Once set up, the clock and games work on wall power without a phone or computer.
- **Want live sessions?** [Connect Dash Bridge on macOS](#connect-a-mac) over Bluetooth or USB. Agents can send questions through the [Model Context Protocol (MCP) server](docs/inbox.md).

The native interface uses [Blood](https://github.com/anomalyco/blood) and OpenGL ES.

## Watch your agents

Press **1** to open [Agents](docs/relay.md). Turn through sessions to check the task, Git branch and context usage. The blocks fill as the context window fills and animate while the agent works. Press the dial for token counts when available. With [OpenCode usage reporting](docs/relay.md#optional-terminal-usage-counters) enabled, Dash shows tokens and leaves the context percentage blank because the event omits the limit.

<p>
  <img src="docs/native-relay.png" width="49%" alt="Agents showing a Codex task and its context usage">
  <img src="docs/inbox.png" width="49%" alt="An agent asking where to run the next test">
</p>

**Answer on the dial.** An agent can ask “Where should I run the next test?” through the [MCP inbox](docs/inbox.md). Turn to **Car Thing**, press once and the answer goes back to the waiting agent. Your editor keeps focus.

## Beyond agents

- **Switch Mac apps.** Use the dial like ⌘Tab. Turn to browse running apps and press to bring one forward.
- **Control playback.** Use [Video](docs/video.md) to play, pause and seek on the Mac. Browse your Spotify library by cover, then click the wheel to start a track.
- **Mirror the device.** [Dash Bridge](#connect-a-mac) shows the active connection in the Mac menu bar. Open the USB mirror there to see the actual display.
- **Go standalone.** Press **•••** for the animated desk clock or play Snake, Orbit and Bloom with the wheel. These run on wall power with the Mac asleep.

<p>
  <a href="docs/stand-by.png"><img src="docs/stand-by.png" width="49%" alt="Dash above the clock in Stand-by, surrounded by falling red characters"></a>
  <a href="docs/bloom-play.png"><img src="docs/bloom-play.png" width="49%" alt="A drone approaches in Bloom, the red first-person arcade game"></a>
</p>

## Connection and performance

**[Bluetooth + USB](docs/radio.md)** · Get the same live agent sessions, MCP questions, album art and media controls over either connection. The Mac companion prefers Bluetooth, switches to USB when a data cable is available and the wireless link drops, and reconnects wirelessly when it can.

Use USB for the first pairing, firmware work and native app updates. The launcher, Settings and games run on wall power even when the Mac is offline. The native desktop runs on Thing Labs 8.9.2.

| Measured on one Car Thing | Result |
| --- | --- |
| Earlier Relay benchmark at 800 × 480 with a 16-strand waveform | **60 FPS** over 99.993 seconds of active rendering |
| Linux startup to first launcher frame submitted | **1.874 s** median of three software reboots with quiet boot and cached shaders |
| Available RAM compared with the earlier Chromium + Weston build | **+91.85 MiB (+27.3%)** |

[Measurements, limitations and reproduction steps](docs/performance.md)

## Install on Car Thing

**Apple silicon, macOS 15+** · The [Dash Mac app](docs/mac-app.md) connects to an existing display without a Python or Node.js installation. The app is available as a local developer build. For stock firmware and full recovery, use the portable installer below.

Use `blood-thing-preview.zip` and its matching `.sha256` file from the same release, or [build the ZIP locally](CONTRIBUTING.md#package-a-preview). Check the download with `shasum -a 256 -c blood-thing-preview.zip.sha256` on macOS or `sha256sum -c blood-thing-preview.zip.sha256` on Linux. Extract the entire ZIP into a folder you plan to keep. With [Python 3.11+](https://www.python.org/downloads/) installed (3.13+ with TLS-PSK support for Bluetooth), open **Install.command** on macOS, **Install.cmd** on Windows, or run this command on Linux or macOS.

```sh
./install
```

- **Already on Thing Labs 8.9.2** — connect normally. The installer checks the display and offers standalone startup and encrypted Bluetooth pairing. The included ARM build runs all nine apps without a compiler.
- **Stock Spotify firmware** — read the [USB requirements](docs/requirements.md) first. The wizard backs up personal data and firmware, verifies the copy and asks before flashing. A failed flash can prevent booting. This is a developer preview. The new flash and recovery code has only been exercised with simulated writes.
- **Returning users** — run `./install start` to connect the companion. It prefers Bluetooth and falls back to USB. In native desktop mode, hold Back for 1.5 seconds to open Settings.

Choose **Native desktop** during setup to boot without the Spotify launcher, Chromium or the vendor updater. Keep [the default Dash face, choose one of eight other symbols or use your own PNG](docs/standalone.md#choose-a-startup-symbol). Dash settles into blinking `//` eyes in the [app grid](docs/native.md#launcher) and app headers. The grid works before Bluetooth connects. An optional [USB startup change](docs/standalone.md#faster-usb-startup) removes a three-second pause.

After the first successful native boot, [check the boot counter](docs/standalone.md#confirm-a-working-startup). Seven unconfirmed boots switched our unit to its fallback system. For faster startup, see [early launch](docs/standalone.md#early-launcher) and [quiet boot](docs/standalone.md#quiet-boot).

[Walkthrough and recovery](docs/install.md) · [Wall power](docs/standalone.md) · [Bluetooth](docs/radio.md) · [Host login](docs/autoboot.md) · [Build from source](docs/native.md)

[App ideas](docs/app-ideas.md) · [App SDK](sdk/README.md) · [Coding agent skill](sdk/SKILL.md) · [Benchmarks](docs/performance.md) · [Browser deck](docs/hardware.md#full-deck-on-thing-labs-892)

## Start the browser simulator

![The Dash simulator showing the app grid](docs/simulator.png)

Install [Blood](https://github.com/anomalyco/blood) 0.0.28. The native server uses Blood's HTTP library and [Anomaly's blood-web](https://github.com/anomalyco/blood-web) at the commit in package.lock. The first build fetches dependencies.

```sh
blood pkg fetch
blood build
./blood_thing
```

Open [the simulator](http://127.0.0.1:8174/) or [the 800 × 480 display](http://127.0.0.1:8174/device). Both views share host state. Stop with Ctrl+C. The default setup needs no accounts. The simulator runs directly in Blood. The native Mac app bundles compiled helpers. The portable command-line bridge and its agent adapters use Python. Node.js is only used for development and tests.

### Agent inbox

Press **I** or open [Inbox](http://127.0.0.1:8174/device#inbox). Run `./blood_thing question` in a second terminal to send a test question to the same inbox agents use over MCP. Turn the dial and press to reply. The host renders cards with Blood Web. Run `./blood_thing display` for the native Blood UI window.

[Connect Claude Code, Codex or another MCP client](docs/inbox.md) · [Check a Car Thing over USB](docs/hardware.md#car-thing-bring-up)

### Share a preview

Run `blood build` and then `./blood_thing YOUR_PRIVATE_IPV4 8175` with your own private IPv4 address in place of the placeholder. Passing an explicit address disables all live adapters. If the native listener times out, use `python3 -I -B scripts/lan.py YOUR_PRIVATE_IPV4`. It relays only simulator routes to a separate Blood preview on loopback. The network preview is plain HTTP. Anyone who can reach it shares its sample state and temporary bookmarks. Use a trusted network. Cameras require a secure browser context such as localhost. Stop sharing with Ctrl+C.

Turn by scrolling, dragging the dial up or right, swiping the screen, or pressing the arrow keys. Press Enter to select. Hold the dial or press H for details or power. Hold Shift while turning to adjust a level immediately. Escape goes back. Press M for all apps, 1–4 for presets, or ? for help.

## Apps

Nine apps fill the first page. Turn once past Bloom or hold Back for Settings. Press **Back** for the launcher. The top-right **•••** button opens Stand-by and wakes the previous screen on a second press. The first four entries are also physical shortcuts. The device ships with connection instructions and local apps. No sample sessions, tracks or rooms are loaded.

| Preset | App | Controls |
| --- | --- | --- |
| 1 | [Agents](docs/relay.md) | Turn through Claude Code and Codex sessions, check activity, branch and usage, and press for details. On a Ghostty or registered Terminal row, press to focus. |
| 2 | [Video](docs/video.md) | Click to play or pause on the Mac. Turn to seek in supported players. |
| 3 | Switcher | Turn through running Mac apps and click to focus. Hold for volume. On Volume, hold to mute and press to finish. |
| 4 | Spotify | Press to start or resume, then press to play or pause. Turn to scrub five seconds per click. Hold to cycle through volume, track changes and scrubbing. Back returns to scrubbing. Previous and Next also work by touch. |
| | Stand-by | A clock with falling red characters and an animated Dash when selected. Shows uptime until the clock is set. |
| | Inbox | Read updates and answer agent questions through MCP. |
| | [Snake](docs/native.md#games) | Turn to steer, press to start, pause or retry. |
| | [Orbit](docs/native.md#games) | Press to stop the spinning arc inside the target on each of three rings. |
| | [Bloom](docs/native.md#games) | Aim at incoming drones, press to fire and hold to pause. Clear 12 with three shields. |

<p>
  <img src="docs/native-grid.png" width="49%" alt="Native launcher with Dash’s eyes in the header">
  <img src="docs/snake.png" width="49%" alt="Snake on Car Thing">
</p>

### Play video on the Car Thing

The [experimental player](https://github.com/himanchau/blood-thing/tree/experimental/player/modules/player) runs local clips and public web video on the Car Thing. It builds separately from the installer and Mac app.

### See the physical screen on your Mac

Connect a USB data cable and choose **Open Mirror** in Dash Bridge. You can also open **[View Dash.command](View%20Dash.command)** or run `sh scripts/view.sh`. This read-only window shows what the Car Thing is drawing. Close it to stop capture. [Learn about playback and mirroring](docs/video.md).

### Connect a Mac

After [standalone setup](docs/standalone.md) on macOS 14+, open **[Bridge.command](Bridge.command)** or run `sh scripts/menu.sh` to install and launch **Dash Bridge**. For live agents, run `blood pkg fetch` and `blood build` first. The app starts the built Blood host when needed. [Setup and permissions](docs/install.md#mac-menu-bar)

Hover over the **//** icon to check whether controls are on Bluetooth or USB. Click it for connection details and **Open Mirror** or **Show Mirror**. USB carries the picture even when Bluetooth handles the controls.

The [Apple silicon preview](docs/mac-app.md#spotify-and-switcher) bundles video controls. Connect a personal Spotify API app to browse Recently Played, Liked Songs and playlists with the wheel. Local recents and pins also work without API setup.

**Terminal option.** After standalone setup, install Python 3.11+ and Blood. Run `sh scripts/mac-bridge.sh` from the checkout to start the bridge and a local Blood host with [local session telemetry](docs/relay.md), Ghostty, Mac and Spotify controls enabled. If a host is already running, its own environment takes precedence. Stop the earlier host before changing adapters. macOS may ask for Automation access. Keep the window open.

For the portable bridge, start the host separately with `BLOOD_THING_AGENTS=1 BLOOD_THING_GHOSTTY=1 BLOOD_THING_MAC=1 BLOOD_THING_SPOTIFY=1 blood run`, then run `./install start` in another window. Omit unused flags. For [Video](docs/video.md) on macOS 14+, run `brew install media-control`. Switcher and the menu app use Apple’s Command Line Tools. Sign in to [Spotify Desktop](https://www.spotify.com/download/mac/) once. The dial launches the player and resumes an existing queue through the Mac. An empty queue may need an initial selection in Spotify. Album art comes from Spotify’s image CDN.

The games run locally on the native device. In the browser simulator their cards explain the physical controls.

## Build an app

Every app has a folder in [apps/](apps/README.md). Start with a working two-channel app, then edit its Blood file while the native watcher is running.

```sh
blood run -- new-app desk-light
blood run -- catalog
```

Open the menu and select **desk-light**. Edit `apps/desk-light/app.blood` and [blood-thing.json](blood-thing.json). The generator registers the new app in `extensions.blood`. See the [app contract](docs/apps.md) and [agent guide](AGENTS.md).

## Display performance

The Agents app shows [288 token blocks](apps/agents/renderer/tokens.blood) shaded by Blood. The filled fraction tracks reported context use. The bright moving cells show activity. The ARM shell batches the blocks with other UI geometry in OpenGL ES. The [browser simulator](renderer/README.md) uses the same Blood code compiled to WebAssembly. See the [Car Thing benchmarks and reproduction steps](docs/performance.md).

## Architecture

Dash retains the original `blood_thing` executable, `blood-thing.json`, `BLOOD_THING_*` settings and device service names so existing installs, pairings and backups stay compatible.

- [apps/](apps/README.md) holds the nine built-in apps. [extensions.blood](extensions.blood) registers them in menu order. [workspace.blood](workspace.blood) connects the Blood host, shared renderer and app graphics packages.
- [shell.blood](renderer/shell.blood) drives native controls and layout. The [C runtime](native/runtime.c) manages Linux input and graphics. The [USB bridge](bridge/session.py) exchanges catalog snapshots, agent cards and live actions.
- [server.blood](server.blood) serves the simulator and owns the device state. [catalog.blood](catalog.blood) defines apps and channels. [main.blood](main.blood) handles dial, power and transport decisions.
- [display.blood](display.blood) uses blood-web to render channel headings, descriptions and readings. [Browser code](web/ui.js) still handles gestures, timers, navigation, animation scheduling, fallback Canvas drawing, camera access and DOM updates.
- [adapters.blood](adapters.blood) handles optional local macOS actions.
- Run `blood test && blood check && blood lint && blood build` for native checks. `npm test` adds HTTP, bridge and tooling tests. `npm run bench` measures 10,000 sequential dial requests to the Blood preview on loopback after warmup. The timings include HTTP and JSON processing and exclude device rendering.

[MIT](LICENSE) · Independent community project. Product names identify integrations.
