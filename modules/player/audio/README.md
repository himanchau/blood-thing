# Mac audio return

From the player directory, run `sh audio/build.sh` with Zig on PATH or
`ZIG` set to the compiler path. The static ARM64 endpoint runs from the
device directory containing the private `root/`. The Mac receiver uses
AudioToolbox. Run `python3 -B audio/test.py` for offline tests. The probe
counts blocks without opening an audio device.

The root builder installs `dash.pa` in `etc/pulse/` and `99-dash.conf` in
`etc/pulse/client.conf.d/`. Use a private, trusted root with a machine ID,
the Dash user (29988), PulseAudio, its pipe sink and native Unix protocol
modules, and their shared libraries. The launcher drops privileges before
starting PulseAudio. No system audio service is reconfigured.

The launcher pipes the raw USB shell's stdout into `audio/play --play` or
`audio/play --probe`. Keep stderr separate from PCM. The stream starts with
`DASHAUD1`. Each block contains `PCM1`, a little-endian 32-bit counter and
1,920 bytes of signed 16-bit stereo PCM at 48 kHz. The receiver checks the
sequence and starts playback with three 10 ms blocks. A four-block Mac queue
bounds local buffering. End-to-end latency also depends on the browser,
USB transport and current audio output.
