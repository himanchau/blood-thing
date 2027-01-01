# USB transport for the device player

Run `sh tunnel/build.sh` from the player directory to build both static
ARM64 endpoints. Pass `x` or `youtube` to build only that endpoint. Set
`ZIG` to the compiler path if Zig is not on PATH.

The launcher runs the host side with Python's standard library.

```sh
python3 -B tunnel/tunnel.py "$remote" --service "$service" --adb "$ADB" --serial "$serial"
```

| Service | Device executable | Permitted TLS names |
| --- | --- | --- |
| x | x-tunnel | Only video.twimg.com |
| youtube | dash-tunnel | youtube.com, youtube-nocookie.com, ytimg.com, googlevideo.com, ggpht.com, gstatic.com and their subdomains |

The handshake rejects mismatched endpoints. The device accepts CONNECT on
127.0.0.1 port 3129 only. The Mac checks the requested host and TLS
ClientHello name independently, pins a public IPv4 address and connects to
port 443. TLS validation stays in the device client. The transport cannot
inspect encrypted paths or distinguish processes sharing device loopback.
Close the session at the end of playback.

Run `python3 -B tunnel/test.py` for offline tests. They compile both
CONNECT parsers and use in-memory TLS handshakes and fake upstreams.
