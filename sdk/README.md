# Build an app for Dash

A Blood app describes a menu entry and a list of channels. The native shell handles the wheel, buttons, touch, text and animation. Start with two channels so you can test wrapping in both directions.

## From source to screen

Run these commands from the repository root with Blood 0.0.28 and Node.js 22 or newer.

```sh
blood pkg fetch
blood run -- new-app my-app
```

The generator runs `./blood_thing new-app my-app`. It writes `apps/my-app/app.blood` and registers `app_my_app()` in [extensions.blood](../extensions.blood). Use a unique ID of up to 26 lowercase ASCII letters, digits and single internal hyphens. Start with a letter. Keep the four existing presets to add the app only to the menu.

For example, edit the generated file to make a two-channel light controller with local sample data.

```blood
namespace blood_thing

pub fn app_my_app() -> App {
    App {
        menu: Preset { id: "my-app", name: "Studio lights" }
        visual: "bars"
        channels: [
            Channel { id: "desk", label: "Studio", title: "Desk lamp", level: .Some(50), step: 5, on: true },
            Channel { id: "shelf", label: "Studio", title: "Shelf", level: .Some(0), step: 5 },
        ]
    }
}
```

```sh
npm run check:apps
npm run check:apps -- my-app
```

Both commands rebuild the host and check the whole catalog. The second also verifies that your app is installed and enabled. With an up-to-date binary, use `node scripts/check-apps.mjs my-app` directly. These checks need no hardware. Run `blood run` for the [browser simulator](http://127.0.0.1:8174/).

## Iterate over USB

Use a paired Car Thing with USB debugging already set up. See [hardware setup](../docs/hardware.md). The native build uses Zig and Clang to target ARM Linux.

```sh
npm run native:dev
```

To choose a specific device, use `npm run native:dev -- SERIAL`. Leave the command running. Saving host code under `apps/<slug>/`, `extensions.blood`, `catalog.blood` or [blood-thing.json](../blood-thing.json) triggers a rebuild and sends the catalog over ADB. The shell applies a complete catalog at once, keeping the active app and selected channel when their IDs still exist. In-memory edits to levels can reset to fixture values.

1. Press the menu button, turn to **Studio lights** and press the dial.
2. Turn to browse, press to adjust, then turn in five-point steps. Hold the dial to toggle the selected lamp. Press Back to leave adjustment.
3. Change a title, save and check that the selection survives. Hold the dial in the menu to toggle the FPS display.
4. Hold Back for 1.5 seconds for Settings on the native desktop or to exit a temporary session.

Run `python3 -I -B scripts/native.py --check` separately for the non-interactive round trip and screenshot checks on a connected device. Treat screenshots as private if they show personal information. The checker does not replace testing physical controls.

## App contract

[The Blood definitions](../catalog.blood) are the source of truth. The shell accepts up to 64 enabled apps, 1–1,024 channels per app and 4,096 enabled channels total. `index` is zero-based. App IDs are unique across the catalog. Channel IDs are unique within an app. Keep IDs stable through renames and reordering.

| Field | Limit |
| --- | --- |
| `menu.id` | 32 ASCII bytes on the wire, 26 in the generator |
| `menu.name` | 62 UTF-8 bytes |
| `channels[].id` | 100 UTF-8 bytes |
| `title`, `label`, `subtitle`, `description`, `status` | 240 UTF-8 bytes each |
| `status_hint` | Set to `true` for temporary instructions. Leave it off for persistent status, warnings and telemetry. |
| `metrics` | Up to three strings, each 72 UTF-8 bytes |
| `level`, `step` | Optional level 0–100, step 1–100 |

Use single-line text. Leave room for long titles on the 800 × 480 display. The wire limits exceed the space available in most rows. For an adjustable channel the shell displays power and level in the first two metric slots.

- `signal` and `bars` show a waveform or an adjustable meter when a level is supplied. `sun` uses the meter.
- `orb` and `record` use the built-in animations. `presence` displays a clock. `camera` draws a viewfinder placeholder. Camera capture is available in the browser.
- A regular channel opens its description on press. `command: true` previews activation. `transport: true` uses player controls. Neither flag grants access to a device or service.

Use four distinct, enabled IDs for `presets`. An app's entry in `steps` overrides channel steps. Set `accent` to a six-digit hex color such as `#ff383d`. Set `idleSeconds` to zero to disable automatic sleep. Use `BLOOD_THING_CONFIG` to select another configuration file. Keyboard mappings in `keys` apply to the browser.

## Execution and safety

The Mac compiles and runs the Blood app definitions. Review third-party source before building. `./blood_thing catalog` exports static fixtures. The checker uses `catalog --raw` to diagnose malformed fixtures before normal validation. The [USB bridge](../bridge/session.py) reads the validated catalog and packs bounded records for the native shell. Catalog updates carry data only. The shell does not download or execute arbitrary per-app code.

New apps start in demo mode. A live action requires a reviewed host adapter in [adapters.blood](../adapters.blood), explicit enablement and a bridge allowlist entry. Keep secrets on the host. Never use channel strings as executable commands. The MCP inbox requires a physical dial press to send an answer. A tap only highlights it.

Custom JavaScript views run in the browser workflow described in [apps.md](../docs/apps.md). A new native visual or gesture requires changes to [the Blood shell](../renderer/shell.blood) and a native rebuild. Keep per-frame rendering local to the device.
