# Native Blood video player

Play a trusted local clip on a paired Car Thing. Blood parses the container and schedules frames with Anomaly's `timeline`. A small ARMv7 host decodes video with the device's existing `libvpx.so.5`. The optional panel build uses Dash's KMS and EGL surface. Playback is silent and runs once.

This developer module does not install a service. The default USB run presents each frame in memory and leaves Dash visible. The separate `--display` flag temporarily stops Dash to put video on the physical panel. Use a private, trusted clip that you have permission to play. There is no browser, network fetch or URL handling.

## Build and test

Run these commands from `modules/player/native` on a Mac with Blood 0.0.28, Clang, Zig and Node.js 22 or later. Put the tools on PATH or set `BLOOD_BIN`, `BLOOD_CC` and `ZIG` to their absolute executable paths. Blood needs its locked timeline package available. Node runs the developer tools on the Mac only.

```sh
blood check && blood lint && blood test
node --test test.mjs
node build.mjs
```

The standalone build writes the ARM executable, shared library and header to the ignored `.local/` directory. The build adapter uses the Blood 32-bit pointer profile to capture LLVM IR, then compiles native ARM hard-float machine code with Clang and Zig.

For display output, build from the full repository so the native Dash surface and KMS sources are available.

```sh
node build.mjs --panel
```

An optional integration test requires FFmpeg with lavfi, libvpx and libvpx-vp9. Set `FFMPEG` if needed. It generates temporary patterns, feeds WebM in 97-byte increments and compares every compressed packet and deadline against FFmpeg and the source frame rate. None of these build or test commands opens ADB.

```sh
sh test-clips.sh
```

## Prepare a local clip

Choose one profile. The runner accepts an existing file in either profile. For other formats, use FFmpeg locally to convert your own input to a new file. Keep each result under 8 MiB to fit the temporary staging budget.

| Profile | Resolution | Frame rate | Constraints |
| --- | --- | --- | --- |
| VP8 in IVF | 800 × 450 | 24 fps | Consecutive timestamps starting at zero, at most 8,192 packets |
| VP9 in WebM | 640 × 360 | 24 or 30 fps tested | Single video track, 1 ms timebase, known cluster sizes, unlaced SimpleBlocks, monotonic timestamps |

```sh
ffmpeg -n -i input.mp4 -map 0:v:0 -an -sn -dn \
  -vf 'fps=24,scale=800:450:force_original_aspect_ratio=decrease,pad=800:450:(ow-iw)/2:(oh-ih)/2,format=yuv420p' \
  -c:v libvpx -deadline realtime -cpu-used 5 -g 12 -lag-in-frames 0 -auto-alt-ref 0 -b:v 800k clip.ivf

ffmpeg -n -i input.mp4 -map 0:v:0 -an -sn -dn \
  -vf 'fps=30,scale=640:360:force_original_aspect_ratio=decrease,pad=640:360:(ow-iw)/2:(oh-ih)/2,format=yuv420p' \
  -c:v libvpx-vp9 -deadline realtime -cpu-used 5 -g 30 -lag-in-frames 0 -auto-alt-ref 0 -b:v 500k clip.webm
```

Use 8-bit 4:2:0 pictures with one visible frame per packet. Each compressed packet must fit within 65,535 bytes. WebM elements other than the segment and cluster headers must fit in the 64 KiB input window. These constraints target simple clips. Unsupported layouts, large keyframes and malformed inputs can stop playback. The WebM parser is a constrained experiment. Avoid untrusted files on a privileged device.

## Run over USB

Use an already paired Car Thing running Dash on USB. Keep it connected, finish any installation or recovery work first, and set both variables explicitly. Select the serial corresponding to the USB Car Thing.

```sh
export ADB="$(command -v adb)"
"$ADB" devices -l
export DASH_SERIAL='<paired USB serial>'
node play.mjs --usb clip.webm
```

To use the panel build on a Dash system with KMS and Supervisor, explicitly request the screen.

```sh
node play.mjs --usb --display clip.ivf
```

The runner checks the Car Thing descriptor, copies the clip and helper files to a private temporary directory, verifies SHA-256 digests, runs the player and checks removal of that directory. The visible run probes one frame offscreen before stopping Dash. It preserves the manual brightness setting and attempts to restart Dash on normal exit, a player crash or a handled signal. Leave the USB cable connected until the command finishes. A lost connection or terminated guard can prevent cleanup or service restoration. If interrupted, check the UI service and start it only if stopped.

```sh
"$ADB" -s "$DASH_SERIAL" shell supervisorctl status blood-thing
"$ADB" -s "$DASH_SERIAL" shell supervisorctl start blood-thing
```

The summary reports frame count, average rate and worst presentation lateness. It measures software presentation timing. The current runner does not implement audio, hardware transport controls or automatic clip conversion.
