# Video and mirroring

## Send a Mac window to Car Thing

On macOS 14 or later, install Apple’s Command Line Tools and run `brew install media-control webp`. Start Dash with `sh scripts/mac-bridge.sh`, or run the [local Blood host and portable bridge](../README.md#connect-a-mac) separately. Enable `BLOOD_THING_MAC=1` on the host.

1. Play a video on the Mac and press preset **2**. Video follows the system’s Now Playing session. You can leave the player in the background.
2. **Click the wheel once** to mirror the picture. When macOS reports a video with a single eligible window and permits screen capture, Dash selects it automatically. Otherwise choose a window in the Mac sharing picker. A full-screen player works best because the whole window is visible.
3. While mirroring, click to play or pause. Turn for previous or next. Press **Back** to stop sharing. Switching apps, opening Settings or entering standby also stops sharing.

Audio stays on the Mac. Before sharing, hold the wheel or tap the center of the footer for play/pause. The active player decides what previous and next do. Some players ignore them. Playback controls always target the Mac’s current media session, which can change independently of the shared window. Protected video may appear blank.

The host uses [media-control](https://github.com/ungive/media-control) for Now Playing metadata and commands. Without it, Dash can post the corresponding media keys if macOS Accessibility access is already available. The browser simulator offers media controls only. Remove the old Chrome extension if you installed it.

### Performance and privacy

Only a physical dial press on the attached device starts the ScreenCaptureKit helper. It captures one window without audio. Frames use lossy WebP in memory and travel on the existing paired link. The bridge waits for a decoder acknowledgement and drops superseded frames to limit latency. The app does not save the video. Anything shown in the window, including subsequent navigation, may be visible on the Car Thing.

| Link | Encoded resolution | Capture limit |
| --- | --- | --- |
| USB | 512 × 288 | 24 fps |
| Bluetooth | 256 × 144 | 10 fps |

These are capture settings. Throughput depends on the scene and connection. Bluetooth has priority by default even when the cable supplies power. To favor video quality, stop the existing bridge and start it with `BLOOD_THING_TRANSPORT=usb ./install start`. The Mac host can stay running.

## See Car Thing on your Mac

Connect the paired USB data cable. In [Dash Bridge](install.md#mac-menu-bar), choose **Open Mirror** or **Show Mirror**. You can also double-click **View Dash.command** or run `sh scripts/view.sh`. This read-only viewer shows the device’s actual 800 × 480 frames, including games, Settings, notifications and private app data. The Bluetooth control bridge can stay connected. Close the window to stop GPU readback. The viewer uses a separate local socket over ADB and opens no network port.

The [simulator](http://127.0.0.1:8174/device) is an independent interactive view of host data. It can send actions. Use the USB viewer when you want to watch the physical display.
