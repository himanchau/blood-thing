---
name: blood-thing-apps
description: Build or modify typed Blood apps for Dash on Car Thing, check the catalog and iterate over USB.
---

# Develop a Dash app

Work from the repository root. Read [AGENTS.md](../AGENTS.md), the Blood skill listed there and the [SDK guide](README.md). Inspect [catalog.blood](../catalog.blood) and [extensions.blood](../extensions.blood) to find existing IDs and the current typed fields.

1. For a new app, choose an unused short lowercase slug and run `blood run -- new-app my-app` with the intended slug. For an existing app, edit its `apps/<slug>/app.blood` entry and keep app-specific helpers in the same folder. See the [app map](../apps/README.md) for folder names and stable IDs. Keep the generator marker in `extensions.blood` intact.
2. Implement the app as a typed `App` with stable channel IDs and a built-in visual. Keep turns immediate. Use short text, red from configuration and deterministic sample data. Preserve existing preset assignments unless the user requests changes.
3. Keep credentials, device calls, network requests and shell commands out of the catalog. New live effects require a reviewed host adapter and bridge allowlist entry. Keep demo and preview paths inert. A custom browser view has no effect on the native shell.
4. Run `npm run check:apps -- my-app` with the actual ID. Correct the reported field and repeat. Run `node --test tests/apps-sdk.test.mjs` for SDK changes and the checks in the repository instructions for release work.
5. For a requested USB iteration, use `npm run native:dev` with the paired device or `npm run native:dev -- SERIAL`. Reuse an active watcher when available. Save the Blood file and verify the title, selection, wraparound, Back and dial behavior. Use `python3 -I -B scripts/native.py --check` separately for hardware round trips and screenshots. Never flash firmware as a test.
6. Report files changed, checks performed and which interactions were verified on hardware. Distinguish fixtures from live integrations and simulated input from physical input.
