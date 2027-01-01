# Native apps

Start with the [app SDK](../sdk/README.md) for the contract, validation and native USB iteration. The [app skill](../sdk/SKILL.md) gives coding agents the same workflow.

Run `blood run -- new-app desk-light` from the repository root, then rebuild. This adds a typed app in `apps/desk-light/app.blood` and calls it from `extensions.blood`. Choose a unique lowercase slug. Use the generated file as a template.

Each App contains a menu Preset, a visual, and one or more Channels with stable IDs. The initial index is zero unless specified. Use `level: .Some(50), step: 5, on: true` for adjustable channels, `command: true` for press-to-activate, or a description for the detail view. Use `signal`, `bars`, `orb` or `record` for the visual. Blood Web escapes user text during rendering. Register any new effects in adapters.blood and enable them only in the local host. Keep the preview free of ambient credentials, local sessions and device actions.

The shared JSON configuration supports four preset IDs, disabled app IDs, the red accent, hardware keys, timeouts and level steps. Only public settings belong in this file. To use a different file set BLOOD_THING_CONFIG. The native host keeps the last 48 bookmarks in memory.

The [app directory](../apps/README.md) lists each built-in app, its stable ID and source. A catalog app needs only its folder and one registration in [extensions.blood](../extensions.blood). Copy both into a checkout to share it. Native visuals and Mac integrations also need explicit build or adapter registration.

## Browser views

For a custom canvas, follow [Stand-by](../apps/standby/view.js). Set `view: true` in the app's `Preset` and export `draw({ctx, accent, time, width, height, frame})` from `apps/<slug>/view.js`. Serve that file at `/views/<id>.js`. Use the supplied time in seconds and keep host requests out of the draw loop. Register the view path explicitly in [the Blood host](../server.blood), [the LAN forwarder](../scripts/lan.mjs) and [the device preview](../scripts/deck.mjs). Only expose public assets.

## Local configuration

Copy `blood-thing.json` to `.local/custom.json` and run `BLOOD_THING_CONFIG=.local/custom.json npm start`. Set four distinct installed IDs in `presets`. Put unused app IDs in `disabled` to hide them from the menu and block input. Choose a six-digit hexadecimal `accent`, `dragPixels` from 3 to 100, `holdMs` from 200 to 2000, `refreshMs` from 1000 to 60000, and per-app `steps` from 1 to 100. See [hardware bindings](hardware.md).
