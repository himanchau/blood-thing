# Video controls and mirroring

## Control what’s playing on the Mac

Start a video in a Mac player or browser and press **preset 2**. Click the dial to play or pause. Turn it to seek in five-second steps when the player supports seeking. With only basic media keys available, the dial skips to the previous or next item.

Video and audio play on the Mac. The [Apple silicon preview](mac-app.md) bundles the playback helper. These controls work over USB or Bluetooth without a screen-sharing picker. The browser simulator also controls the Mac player.

## Developer experiments

Native YouTube playback on Car Thing is still in development.

The bridge reserves the `YOUTUBE1` capability for displays with a compatible receiver. Only after such a display requests a handoff does the helper try to identify the active video. It checks Now Playing metadata first. For Chrome, a fallback requires existing Automation access and a unique title match in a normal window. The handoff contains the video ID, elapsed milliseconds and play state. The shipping display does not advertise this capability.

Older test builds used a Mac window capture helper or queued direct clips. Neither workflow is required to use the playback controls.

## See Car Thing on your Mac

Connect the paired USB data cable. In [Dash Bridge](install.md#mac-menu-bar), choose **Open Mirror** or **Show Mirror**. You can also double-click **View Dash.command** or run `sh scripts/view.sh`. This read-only viewer shows the device’s actual 800 × 480 frames, including games, Settings, notifications and private app data. The Bluetooth control bridge can stay connected. Close the window to stop GPU readback. The viewer uses a separate local socket over ADB and opens no network port.

The [simulator](http://127.0.0.1:8174/device) is an independent interactive view of host data. It can send actions. Use the USB viewer when you want to watch the physical display.
