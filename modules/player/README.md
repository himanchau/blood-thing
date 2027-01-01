# Experimental Dash player

Play video on the Car Thing over USB. This is a developer module on the `experimental/player` branch. It ships separately from the Dash installer and Mac app. It does not install a service, change boot settings or flash firmware.

| Input | Playback on the Car Thing | Audio |
| --- | --- | --- |
| Local IVF or WebM | [Native Blood player](native/README.md) with Anomaly timeline, libvpx and optional KMS output | Silent |
| Public, embeddable YouTube video | Firefox ESR runs the YouTube iframe player | [Returns to the Mac](audio/README.md) |
| Public X video | Firefox ESR plays selected unencrypted H.264 HLS video segments | Silent |

The web receiver runs in a temporary ARM64 Linux filesystem. The device requests and decodes the video. The Mac supplies an [allowlisted HTTPS tunnel over USB](tunnel/README.md) and receives YouTube audio. No Mac display capture or transcoding is involved. The tunnel needs an online Mac and only handles the selected service. It does not give the device general internet access.

The native player has its own [build, clip preparation and test instructions](native/README.md). It does not require the browser runtime below.

## Build the web receiver

Use a complete checkout on Apple silicon with Command Line Tools, Python 3.11+ with lzma, Zig (tested with 0.17.1), curl and GLib's `glib-compile-schemas`. Tests also use Node.js 22+. If needed, set `ZIG` to an absolute compiler path. From the repository root run

```sh
cd modules/player
sh build.sh
sh test.sh --built
sh runtime/build.sh
(cd runtime/out && shasum -a 256 -c root.tgz.sha256)
```

The [runtime builder](runtime/README.md) downloads pinned, checksum-verified Debian packages. Allow at least 1 GiB of scratch space. The archive, browser profile, executables and package cache stay local. Keep the browser pins current before visiting untrusted content. `sh test.sh` runs a smaller offline suite without a cross-build. Neither test command opens a device or contacts a video service.

## Play over USB

Use a trusted, already provisioned Dash device running the direct KMS display with root ADB, Supervisor and at least 1 GiB free on `/var`. Connect one USB data cable, keep it connected during cleanup and put Android Platform Tools on PATH. You can also set `ADB` to its executable. Check the paired device in `adb devices -l` and set `DASH_SERIAL` locally. Avoid putting serials, personal URLs or signed links in shared scripts or logs.

Run one command at a time from this directory. Replace the quoted placeholders with public content you have permission to play.

```sh
export DASH_SERIAL='YOUR_USB_SERIAL'
python3 -B play.py --usb youtube 'VIDEO_ID_OR_WATCH_URL' --start 0
python3 -B play.py --usb handoff
python3 -B play.py --usb x 'PUBLIC_VIDEO_TWIMG_PLAYLIST_URL'
python3 -B play.py --usb x --lookup-public 'PUBLIC_X_POST_URL'
```

- **YouTube** accepts an 11-character ID, HTTPS watch URL or youtu.be link. Set the start time in whole seconds. Each run uses a fresh profile. Sign-in, restricted embeds, DRM and Netflix are unsupported.
- **[Wheel handoff](handoff/README.md)** needs the Dash Mac app and previously granted Now Playing access. After staging, open Video with preset 2 and click the wheel when **Play on Dash** appears. The helper rechecks the video ID and pauses Mac playback before opening the same video at the reported position. Resume the original manually if needed. An existing forced USB session can block handoff.
- **X** accepts a public video.twimg.com master or variant playlist for supported 640 × 360 or 480 × 270 fragmented MP4 video. Only `--lookup-public` with a public post URL sends its author and post ID to the third-party service api.fxtwitter.com. The Mac validates the response before passing the selected playlist to the device. Cookies and share parameters are omitted.

Click the wheel during playback to pause or resume. Press **Back** to exit. The receiver renders at 480 × 288 and scales to the panel. Expect startup delay while transferring and expanding a fresh runtime. The session guard defaults to four hours. To shorten it, put `--seconds 120` before the subcommand (range 45–14400).

## Limits and recovery

This is an experimental integration. Prior hardware trials played public X video and returned YouTube audio to the Mac. YouTube playback can stop early under memory pressure. The packaged one-click handoff still needs an end-to-end hardware test.

The launcher validates the USB target and uploaded files, then uses a new private directory under `/var`. It temporarily raises Linux's `vm.watermark_scale_factor` from 10 to 230 for earlier cache reclamation. The display guard temporarily stops the Dash UI, preserving the manual backlight level. The session watches for low memory, receiver failure and lost endpoints. On exit it attempts to restore Dash and the original watermark, then checks ownership and locks before deleting the staged directory.

After an interruption, reconnect the same device and check its state before retrying.

```sh
"${ADB:-adb}" -s "$DASH_SERIAL" shell 'supervisorctl status blood-thing; cat /proc/sys/vm/watermark_scale_factor; ls -d /var/dash-player-*'
```

Expect `RUNNING`, a watermark of 10 and no staging directory. If recovery failed, restart the device normally and verify Dash before trying another session. A leftover directory may contain browser data. Remove only the exact directory reported by the failed run after confirming no player is running. Never publish it, the runtime archive, session logs or device identifiers.
