# One-shot YouTube handoff

From the player directory, run `sh handoff/build.sh` and
`python3 -B handoff/test.py`. The tests use a simulated USB client
and synthetic Now Playing data.

The launcher invokes `handoff/arm --arm` with an absolute `ADB` executable
and the paired `DASH_SERIAL`. The installed Dash app supplies the helpers.
Set `DASH_APP` to a trusted app bundle if it lives outside Applications.
Individual `DASH_HANDOFF` and `DASH_MEDIA_CONTROL` executable paths override
the bundle. `DASH_ARM_SECONDS` accepts 1–300 seconds and defaults to 60.

Select Video (preset 2 by default) and wait for **Play on Dash**. Only the
wheel press triggers the existing helper. It uses previously granted access.
The session returns a validated 11-character video ID and whole start seconds
separated by a tab. Pass stdout directly to the launcher and avoid logging
it. No full URL or media title crosses USB.

While armed, the temporary USB connection takes priority over Bluetooth
and ordinary USB. Agent updates and other remote controls pause. The normal
bridge can reconnect after the session detaches. No other app is stopped.
An existing forced USB session wins and returns exit 75. Exit 2 indicates
invalid arguments or missing helpers. Any other nonzero exit means the
request was cancelled, timed out, disconnected or could not be resolved.
