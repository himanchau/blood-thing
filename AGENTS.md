# Working on Dash

Read README.md, docs/apps.md and the Blood skill in ../blood/skills/blood/SKILL.md or ~/.blood/default/share/skill/SKILL.md. Use Blood and Anomaly's blood-web for new apps. Run `blood run -- new-app my-app` and edit the generated apps/my-app/app.blood. Preserve existing presets unless asked to change them. Check available APIs with `blood pkg search` and `blood map --sig`.

Read [the app SDK](sdk/README.md) and [the app skill](sdk/SKILL.md) when building Car Thing apps. Use renderer/shell.blood for native input and layout. Run `npm run check:apps` and `npm run test:native` for native work. Reuse the active native watcher. See [the USB guide](docs/native.md) for hardware checks.

For the browser, keep input decisions in main.blood, views in display.blood and local effects in adapters.blood. Keep each app’s Blood entry, helpers, icons and optional renderer under apps/<slug>/. See [the app directory](apps/README.md). Keep network previews isolated from live actions and private data. Never expose secrets in the shared configuration.

Run `blood test && blood check && blood lint && blood build`. Use `npm test` for host and bridge checks. Test /device at 800 × 480 and the simulator. Use fake media devices in automation. Never flash hardware as part of a test.

For installer changes, read docs/install.md and docs/firmware.md. Run `npm run test:installer`. Use synthetic devices for setup, boot registration and firmware tests. Never put .local, firmware, personal backups, serials, host binaries or credentials into release archives. Review installer/release-files.txt before packaging.
