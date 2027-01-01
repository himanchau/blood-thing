# Contributing to Dash

Start with the [simulator](README.md#start-the-browser-simulator). No accounts or Car Thing are required. Use Blood 0.0.28, Node.js 22.13 or newer with SQLite support, Python 3.11+ and a C compiler.

## Develop

1. Run `blood pkg fetch` and `blood run`. Open http://127.0.0.1:8174/.
2. Press M for Apps, turn with the arrow keys, select with Enter and return with Escape. Test at [800 × 480](http://127.0.0.1:8174/device) too.
3. For a new app, start with the [SDK](sdk/README.md) and keep the implementation in its [app folder](apps/README.md). Design each primary action for the wheel and Back. Keep touch as a shortcut. Make offline and disconnected states explicit.
4. Use `.local/` for personal settings. Check [the native guide](docs/native.md) before testing on your own device.

## Check your change

| Area | Local command |
| --- | --- |
| Blood host and JavaScript tests | `npm test` |
| App catalog | `npm run check:apps` |
| Native input and rendering | `npm run test:native` |
| Installer, recovery and standalone startup | `npm run test:installer` |
| Bluetooth transport fixture | `npm run test:radio` |

Use simulated devices for automated tests. Keep firmware, backups, device identifiers, pairing keys, session data and private screenshots out of commits and issue reports.

Include a short reproduction and list the checks you ran. For UI changes include an 800 × 480 screenshot using sample data. For timing changes include the device, workload, before and after readings and measurement boundaries. See the [benchmark notes](docs/performance.md).

## Package a preview

The [release list](installer/release-files.txt) controls ZIP contents. Review each new file before adding it in sorted order. Keep contributor automation outside the ZIP. If native code or the catalog changed, [rebuild the ARM payload](docs/native.md#development-build) with `npm run build:bundle` and review the manifest.

Run `npm run release:zip` and check the result with `(cd dist && shasum -a 256 -c blood-thing-preview.zip.sha256)`. Extract the archive into a new directory, run `./install --help` and repeat the installer tests there. Keep physical flash and recovery validation separate from these tests.

## Test the installed runtime

Run `python3 -I -B tests/test_runtime.py`, `python3 -I -B tests/test_agents.py` and `python3 -I -B tests/test_bridge.py` from the project root. These checks use disposable pairing data and local fixtures. The desktop, installer, telemetry and bridge do not require Node. The development watcher, renderer build scripts and JavaScript test suite still use it.

The [Blood startup experiment](system/boot/README.md) boots Linux in QEMU. Its separate device check uses RAM and the existing graphics libraries. Never flash the experimental image.

## Before sharing a change

Review the staged diff and the commits you plan to push. Check the author and committer addresses in `git log --format=fuller`. To keep your email private, [set a GitHub noreply address](https://docs.github.com/en/account-and-profile/how-tos/email-preferences/setting-your-commit-email-address) before committing.

Use sample sessions in screenshots. Remove local paths, project names, prompts, device identifiers and pairing data from issue reports. Never attach firmware backups, logs with private data or a copy of your working directory. A file deleted in a later commit can still be read in the earlier one.

## Export a public source snapshot

For an initial public release from a private development checkout, run `node scripts/release-snapshot.mjs` in the committed Git repository. This maintainer tool checks the file list, creates `dist/blood-thing.bundle` with one root commit on `main`, and verifies it in isolation. It leaves local history untouched. The installer ZIP omits this tool.

Clone the bundle into a fresh folder and review it before publishing. Use that clone as the public repository. Pushing the original development branch would expose its earlier commits, including files since removed from tracking. Keep subsequent public contributions on the public branch to preserve contributor history.
