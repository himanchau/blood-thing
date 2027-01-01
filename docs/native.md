# Native Car Thing shell

The Car Thing runs the shell, draws every frame and reads the wheel locally. The Mac builds the app catalog, connects agents and handles optional live actions. Use a temporary USB session or [install the standalone service](standalone.md) on Thing Labs 8.9.2. Both keep the original launcher available.

## Launcher

![The nine-tile launcher with sample data captured from the device GPU](native-grid.png)

The native desktop starts on Apps. Dash’s eyes blink, occasionally double-blink and glance toward the next selection as you turn the dial. They also appear in app headers, games and Settings. Turn clockwise to advance across each row, then press or tap a tile. More than nine entries spill onto the next page. A bridge reconnect preserves focus by app ID. Holds fire once at the threshold, even while the display is idle. Release after a hold does nothing. The default dial threshold is 520 ms and the Back threshold is 1.5 seconds.

Blood owns tile positions, paging and touch targets in `renderer/shell.blood`. Each app can supply a 24 × 24 [icon.svg](../apps/snake/icon.svg) with static shapes. The folder name determines its ID unless the SVG root sets an explicit ID for an existing device binding. Shared icons live in [renderer/icons](../renderer/icons/). Apps without an icon use the grid symbol. Run `node scripts/icons.mjs --web` to refresh the browser atlas or `node scripts/icons.mjs` with rsvg-convert and ImageMagick to refresh both atlases, then rebuild the ARM app. Normal builds use the checked-in assets. The bundled marks come from [Lucide](https://lucide.dev/) under the [included license](../licenses/Lucide.txt).

## Games

Snake, Orbit and Bloom use [Blood simulation](../renderer/games.blood) on the ARM processor and [local GLES drawing](../native/games.c). They work on wall power. Returning to the launcher or switching apps pauses a game. Scores and bests are held in memory for this session.

![Snake on the Car Thing](snake.png)

**Snake** starts with a dial press. Turn left or right relative to the direction of travel. Collect red food and avoid the edges and tail. Press to pause, resume or retry. The simulation queues two quick turns and only redraws when the board changes.

![Orbit preview rendered locally with the game drawing code](orbit.png)

**Orbit** starts with a dial press. Stop the red arc inside the white target once on each ring, from outside to inside. The arc gets faster on every ring. The button registers on the downstroke. A centered first pass earns 1,000 points. Each degree off center costs 25 and each extra lap costs 200. A stop outside the gate or three full laps without a press scores zero for that ring. Back pauses the round. Press to resume or retry.

![Bloom rendered on Car Thing](bloom.png)

**Bloom** is a first-person game. Press to start. Turn to line up the crosshair, then press to fire when **FIRE** appears. Arrows guide you to offscreen targets. Each drone that reaches you costs a shield. Hit 12 to clear the vault. Consecutive hits increase your score. Hold to pause, press to resume or retry.

The [Blood renderer](../apps/bloom/renderer/game.blood) casts 800 wall rays and draws the room, rotating petals, sparks and emitter into an 800 × 480 intensity buffer. GLES presents one sample per physical pixel. The whole game uses shades of red. Its 384,000-byte buffer is local to the device.

## First run

For the portable ARM release use the [guided installer](install.md). It can remember this device and offer automatic USB launch. Sample apps and JSON settings work without a local build. Start the separate Blood host for MCP and live adapters.

## Development build

Use a trusted device with authorized USB ADB and the [tested toolchain](performance.md#native-experiment). On the Mac, install Blood 0.0.28, Node.js 22+, Clang, Zig and Android SDK Platform Tools. Set `ADB`, `BLOOD_CC` or `ZIG` to absolute executable paths if needed. From the repository root, run these commands with the serial from `adb devices`.

```sh
blood pkg fetch
npm run check:apps
python3 -I -B scripts/native.py --check SERIAL
npm run native:dev -- SERIAL
```

The last two commands also accept a serial stored locally in `.local/paired-device`. On a paired Mac, double-click **Native.command** to start. Keep one session open. If USB power is lost, wait for the device to boot and start the session again. The browser deck has its own [Start.command workflow](hardware.md#full-deck-on-thing-labs-892).

The launcher builds stale targets, checks the firmware version and verifies the SHA-256 of the ARM executable, library and catalog after copying them to a fresh temporary directory. It reuses the local Blood host on 127.0.0.1 port 8174 or starts one. Native traffic travels through an ADB shell stream. The launcher requests exclusive access to the controls while the shell is running.

## Controls

| Control | Action |
| --- | --- |
| Presets 1–4 | Open Agents, Video, Switcher or Spotify by default |
| Turn and press | Move and select, or adjust a level |
| Top-right ••• | Enter Stand-by or wake the previous screen |
| Back | Leave a detail view, open the app menu or close it |
| Hold the dial in the menu | Toggle the frame counter |
| Tap a choice in Inbox | Highlight the answer |
| Press the dial in Inbox | Send the selected answer |
| Hold Back for 1.5 seconds | Open Settings on the native desktop, exit in compatibility or temporary sessions |

Control hints fade after three seconds. Opening an app, turning the wheel, pressing a button or tapping the screen brings them back. Steering during a game leaves the board clear. Playback updates and agent refreshes keep their current status visible without restarting the hint timer.

On the standalone deck, Settings is the last item in Apps. The shell maps list scrolling separately from numeric controls. Clockwise advances horizontal choices and raises volume and brightness with the standard dial setting. The device stores brightness, the Stand-by delay, dial direction and frame counter across restarts. See [Settings and startup](standalone.md#choose-a-startup-symbol) for the microphone activity indicator and brightness controls. Ctrl+C ends the computer session. A standalone shell continues locally. After 90 seconds of inactivity most apps switch to Stand-by. Turn to wake. Use `idleSeconds` in [blood-thing.json](../blood-thing.json) to change that timeout. Try `./blood_thing question` in another terminal to test the [agent inbox](inbox.md).

## App development

Use the [SDK guide](../sdk/README.md) or give a coding agent the [app skill](../sdk/SKILL.md). Once the watcher is running, generate and check an app in a second terminal.

```sh
blood run -- new-app my-app
npm run check:apps -- my-app
```

Edit `apps/my-app/app.blood` and save. After a 250 ms delay the watcher rebuilds the host executable, validates the catalog and sends the snapshot. It also watches the selected JSON configuration. A failed build keeps the last working catalog. The menu picks up new apps automatically. Active app and channel IDs survive a reload when present. Temporary values can reset.

Only the in-memory catalog and settings update this way. Rebuild and reinstall standalone mode to persist changes or replace the renderer. Restart the computer session for bridge changes. Restart an independently running host for adapter or server code changes. Review app code before compiling. It runs with the host user's permissions.

## Where the code runs

| Layer | Responsibility |
| --- | --- |
| [Blood shell](../renderer/shell.blood) and [token grid](../apps/agents/renderer/tokens.blood) | ARM input decisions, layout commands, animation geometry and wave shaders |
| [Native runtime](../native/runtime.c) | Event loop, catalog state, evdev, [direct DRM/KMS scanout](../native/kms.c), Wayland fallback, EGL, OpenGL ES, FreeType and HarfBuzz |
| [USB bridge](../bridge/session.py) | Validated records, host connectivity, inbox updates and allowlisted actions |
| [Blood host](../server.blood) | App definitions, MCP queue, loopback API and optional macOS adapters |

The [Mac launch command](../README.md#connect-a-mac) enables [Claude Code and Codex telemetry](relay.md), Ghostty, Mac and Spotify adapters. [Video](video.md) follows Now Playing. A wheel click starts Mac Picture in Picture or plays a queued link. Only the visible app requests updates. Inbox and the clock continue in the background. New Blood apps start with local channels and built-in visuals. Custom native drawing requires a renderer change and rebuild. The ARM backend is experimental and pinned to Blood 0.0.28.

## Viewing the device on your Mac

Open **View Dash.command** with the paired device connected over USB. The read-only viewer receives display frames independently of the active controls bridge. See [video controls and mirroring](video.md).

## Verification

The standalone offscreen commands below use a Wayland session. On a device using [direct scanout](standalone.md#early-launcher), open the USB mirror to inspect the active frame instead.

Run `npm test` for the host and bridge suite and `npm run test:native` for the Blood renderer and synthetic Linux input events. Neither needs a device. Run `python3 -I -B scripts/native.py --check` for a paired device. It draws each enabled screen and the menu in an offscreen EGL surface, runs navigation checks with a sample question and saves 800 × 480 captures in `.local/native-captures/`. It never grabs controls or sends a real answer. Test the physical controls separately.

On a direct KMS installation, the GPU driver only permits one active EGL display. Use **Open Mirror** to view the live screen. For offscreen checks or snapshots, stop the companion and run `./install standalone stop` before the check and `./install standalone start` afterward. Keep USB connected. The check never stops the running display automatically.

For an offscreen app screenshot, connect the paired USB cable and start the local Blood host. Run `python3 -I -B scripts/native.py --snapshot spotify` with ImageMagick installed. Add `--settled` after the app name to capture the screen after the hints have faded. The paired GPU renders the current host data offscreen at 800 × 480 without opening the app on the display or starting playback. You can also name `video`, `mac` or `relay`. PNGs in `.local/native-captures/` may include private media or project names. Review them before sharing.

For frame counts run `BLOOD_THING_PROFILE=1 npm run native:dev`. Each RATE line reports swaps and elapsed seconds. The Agents app shows context blocks. Other apps using the signal visual can use `BLOOD_THING_STRANDS=0` for bars or 1–128 for the ribbon. Static screens skip unnecessary redraws. See [measurements and limits](performance.md).
