# Dash apps

Each folder has a typed Blood entry called `app.blood`. Start there to change the menu label, channels or controls. The [registry](../extensions.blood) sets the default order. The first four hardware shortcuts come from [blood-thing.json](../blood-thing.json). Keep the IDs below stable so saved presets and older bridges continue to work.

| App | ID | Where to look |
| --- | --- | --- |
| [Agents](agents/app.blood) | `relay` | [Claude and Codex telemetry](agents/telemetry.py), [terminal focus](agents/relay.py), [token grid](agents/renderer/tokens.blood) |
| [Video](video/app.blood) | `video` | [Mac PiP](video/YouTube.swift), [media controls](video/YouTubeControl.swift) and [on-device playback](video/player.h) |
| [Switcher](switcher/app.blood) | `mac` | Focus, volume and mute. The [Mac helper](../scripts/mac.sh) also serves Video. |
| [Spotify](spotify/app.blood) | `spotify` | [Desktop controls](spotify/spotify.js) and [cover art](spotify/artwork.py) |
| [Stand-by](standby/app.blood) | `companion` | [Red rain](standby/renderer/standby.blood) and [browser view](standby/view.js) |
| [Inbox](inbox/app.blood) | `inbox` | [MCP tools](inbox/mcp.blood), [tickets](inbox/tickets.blood) and [Blood UI panel](inbox/panel.blood) |
| [Snake](snake/app.blood) | `snake` | [Wheel steering and rules](snake/renderer/game.blood), [drawing](snake/draw.h) |
| [Orbit](orbit/app.blood) | `orbit` | [Ring timing and scoring](orbit/renderer/game.blood), [drawing](orbit/draw.h) |
| [Bloom](bloom/app.blood) | `bloom` | [Simulation and raycasting](bloom/renderer/game.blood), [drawing](bloom/draw.h) |

## Add an app

From the repository root, run `blood run -- new-app desk-light`. Edit `apps/desk-light/app.blood` and run `npm run check:apps -- desk-light`. The generator adds one call to the registry. Run `blood run` to try it in the simulator. See the [SDK](../sdk/README.md) for the wheel, channel data and USB workflow.

- **Catalog and actions.** Blood discovers host files recursively in the `blood_thing` namespace. A running native watcher rebuilds the catalog after edits. The host sends data to the device. Live actions must also be registered in the host and allowed by the bridge.
- **Icons.** Each built-in app supplies an `icon.svg`. New apps use the grid icon until their [icon is built](../docs/native.md#launcher).
- **Device graphics.** A nested `renderer/package.blood` is a separate Blood package registered in [the workspace](../workspace.blood) and [renderer dependencies](../renderer/package.blood). The shell shares input, layout, timing and the OpenGL ES backend across apps. Changing graphics or native drawing code requires a new build. Run `npm run test:native` and follow the [build guide](../docs/native.md#development-build).

Run tests from the repository root. Keep real session data, device identifiers and pairing credentials out of app folders.
