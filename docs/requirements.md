# Firmware setup requirements

Use this guide only for the original Spotify Car Thing (Superbird). If your device already runs Thing Labs 8.9.2 with ADB, skip the firmware steps and go to [running the native shell](native.md).

## Before connecting

- Use a reliable data-capable USB cable, a direct USB port and stable power. Disconnect other Car Things and Amlogic devices. The recovery USB IDs are shared by multiple products. Confirm the physical device yourself.
- Have space for a private backup of about 3.7 GB, the 307 MB download and temporary files for extraction and readback. The wizard checks for at least 6 GiB free at each of the backup and checkout locations. Allow 10 GB free as a working margin when they share a drive. Keep the backup off the device and out of source control.
- Use a trusted checkout, Python 3.11 or newer with `venv` and `pip`, Git, libusb 1.0 and internet access. The installer uses its own environment under `.local/installer/`. It leaves system packages, driver configuration and USB permissions to you.
- The application launcher needs Node.js 22 or newer and [Android SDK Platform Tools](https://developer.android.com/tools/releases/platform-tools). The wizard can fetch local copies for supported platforms. ADB works after an ADB-enabled firmware boots. A blank screen in recovery mode uses a separate USB protocol.

| Host | USB prerequisites |
| --- | --- |
| macOS | Install libusb with `brew install libusb`. Match the CPU architecture of Python and libusb. The original setup used Apple Silicon and Python 3.13. |
| Linux | Install libusb 1.0 and Python's venv package through your distribution. Grant your account access to USB device `1b8e:c003` using local device policy. Avoid running the whole installer as root. |
| Windows | Use Python 3.11+ and Git for Windows. Use `py -3` in place of `python3` if needed. PyUSB needs the libusb 1.0 DLL and a compatible USB driver for the recovery interface. Check the [upstream Windows instructions](https://github.com/ThingLabsOSS/superbird-tool/blob/da05fb49f7ebb2d0aebff128d3e197fd087d1709/Readme.md#windows) and verify the target before changing drivers. |

## Check the tools and archive

The setup wizard handles these steps. For troubleshooting, run the individual commands below from the repository root. They do not require a connected device.

```sh
python3 installer/provision.py setup
python3 installer/provision.py verify
python3 installer/provision.py download
```

- `setup` fetches a fixed [Thing Labs superbird-tool revision](https://github.com/ThingLabsOSS/superbird-tool/tree/da05fb49f7ebb2d0aebff128d3e197fd087d1709). This project uses its vendor partition support. The upstream project now recommends other general-purpose flashers. The environment pins [PyUSB](https://github.com/pyusb/pyusb/tree/3241c0e6a7debafd7597925e8403d9d3ea02ed93), [pyamlboot](https://github.com/superna9999/pyamlboot/tree/d2857f4371bcdb7a90d885f24987e03b6d647a8a) and setuptools 84.2.1.
- `verify` checks the toolkit revision, source and image digests, Python package revisions and USB library sources offline. If setup was interrupted or verification fails, move only the affected `.local/installer/.venv` or `.local/installer/superbird-tool` directory aside, then rerun setup. Preserve any backups.
- `download` fetches [Thing Labs 8.9.2](https://thingify.tools/firmware/P3QZbZIDWnp5m_azQFQqP/Sn_vBLpPfJjic6DZtCj6k), specifically `8.9.2-thinglabs_norndis.zip` for USB ADB without RNDIS networking. It verifies the file before publishing `.local/installer/thinglabs.zip`. It also verifies a cached copy before reuse. It never extracts the archive.

The expected archive is **307,241,189 bytes**. Its SHA-256 is pinned to the copy used in this project. A match confirms identical bytes. Publisher authenticity has not been independently established.

```text
b274ed2dbf4b16e587cf0d65ac99ff127270ee86f439207bc6e5498b5afa2125
```

On a mismatch, stop and check the release. Keep the pin unchanged. Move a damaged cached archive aside before retrying.

## Identify the recovery stage

Unplug the Car Thing, hold preset buttons **1 and 4**, connect the USB cable, then release the buttons. A black screen is expected. Run `python3 installer/provision.py detect`. This reads USB descriptors without changing boot state.

| Result | Next step |
| --- | --- |
| `bootrom` | One GX-CHIP recovery device is present. Confirm it is your Car Thing, then run `python3 installer/provision.py prepare` once. |
| `burn` | One M8-CHIP device is present. Skip preparation and proceed to backup. |
| `absent` | No recovery device is visible. Check the cable, port and button sequence. A normally booted device may already be accessible over ADB. |
| `ambiguous` | Stop. Remove other candidates, check driver access and run detection again. A missing or unreadable product name also yields this result. |

`prepare` uses the upstream temporary vendor boot sequence in RAM. It verifies the resulting burn mode. None of these commands backs up or writes the installed firmware. Before any later flash, finish and verify the backup. Flashing can erase settings or leave the device unable to boot, even with a backup.

For offline regression tests run `python3 -B -m unittest installer.test_provision`. These tests use synthetic USB descriptors, mocked commands and temporary files. They never connect to a device.
