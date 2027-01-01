# Video and mirroring

## Play a video link on Car Thing

Use the current standalone build and [Dash Bridge](install.md#mac-menu-bar) on a Mac. Install FFmpeg with the libvpx VP8 encoder and optionally media-control for Mac playback controls. Check with `ffmpeg -hide_banner -encoders | grep libvpx`. Casting works over Bluetooth and USB.

1. In the Dash menu on the Mac, choose **Cast Video…**. Paste a direct HTTPS URL to an MP4 or WebM clip you have permission to play. Click **Queue Video**.
2. On Car Thing, press **2** and click the wheel. This consumes the queued link. Allow time for the Mac to download the clip before playback starts.
3. Click to pause or resume, turn to seek five seconds within the buffered video, or press Back to stop. Click after the last frame to replay. Leaving the app or disconnecting the bridge releases the buffer.

Before casting, turning controls previous and next on the Mac. Holding the wheel sends play/pause to the Mac. The browser simulator only controls the Mac player.

### Playback and limits

The tested Car Thing has no internet route. The Mac downloads the clip, converts it to VP8 and transfers compressed packets over the paired connection. The ARM app decodes VP8, schedules frames, draws them with OpenGL ES and handles the wheel locally. It uses no Mac screen capture or browser. This is a Dash-specific feature. It does not implement Google Cast.

| Paired link | Encoded dimensions | Target frame rate |
| --- | --- | --- |
| USB | 640 × 360 | 24 FPS |
| Bluetooth | 384 × 216 | 20 FPS |

This preview plays silent video only. Limits are 128 MiB per download, a 90-second download timeout, the first five minutes and 24 MiB of compressed data in device RAM. Playback can pause while the buffer fills. A webpage link, subscription player, protected stream or playlist will not work. Use a trusted direct media link. A clip with a private signed URL grants access to anyone who has that URL.

The Mac keeps one local link in `.local/cast.url` with owner-only permissions. The next request consumes the file and rejects links older than 15 minutes. Queueing another link overwrites it. Downloads use temporary storage. URLs stay on the Mac. No cookies or browser login sessions are imported. Earlier device releases can still request their original window capture feature when used with a compatible bridge.

## See Car Thing on your Mac

Connect the paired USB data cable. In [Dash Bridge](install.md#mac-menu-bar), choose **Open Mirror** or **Show Mirror**. You can also double-click **View Dash.command** or run `sh scripts/view.sh`. This read-only viewer shows the device’s actual 800 × 480 frames, including games, Settings, notifications and private app data. The Bluetooth control bridge can stay connected. Close the window to stop GPU readback. The viewer uses a separate local socket over ADB and opens no network port.

The [simulator](http://127.0.0.1:8174/device) is an independent interactive view of host data. It can send actions. Use the USB viewer when you want to watch the physical display.
