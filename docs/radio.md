# Bluetooth and USB for the Mac companion

After USB setup, either connection carries the same app data and dial actions. Plug into a wall charger for wireless use or connect a USB data cable for wired use. The bridge automatically prefers a paired Bluetooth connection when available. Initial pairing, firmware backup and recovery require USB.

The Car Thing can run its apps on wall power. To exchange live data with the host, the optional `blood-radio` worker accepts one Bluetooth Classic RFCOMM stream on channel 23. The host learns the adapter address and provisions a shared key over a trusted USB connection. When a key is present, the startup script enables incoming Classic connections on a powered controller if needed. It restores that setting on normal exit unless the device has since become discoverable. The worker never enables discovery, accepts pairing prompts or starts a TCP listener. The host OS may still ask for Bluetooth permissions or pairing.

## First connection

Choose Bluetooth during [standalone installation](standalone.md) or run `./install bluetooth enable` over USB after stopping the standalone app with `./install standalone stop`. Start the companion with `./install start`. On macOS allow Bluetooth access for the launching application. If a permission was declined, check System Settings → Privacy & Security → Bluetooth, then restart the companion. On Windows and Linux the helper uses the Python interpreter that performed pairing. The radio uses the provisioned address directly. It does not scan for nearby devices.

The cleartext private key is protected by filesystem permissions on each side. Use a trusted computer and USB cable. The device allows authorized USB root access. Rotate the key if either copy may have been exposed. To use only the cable, run `./install bluetooth disable` after stopping the shell. Keep the project directory private.

## Runtime contract

The Mac bridge needs Python 3.13 or newer with OpenSSL PSK support for Bluetooth. Check the selected interpreter with `"$(./install --print-python)" -c 'import ssl; print(getattr(ssl, "HAS_PSK", False))'`. If that prints False, USB still works. The bridge never downgrades the wireless link to plaintext.

[The device worker](../native/radio.c) expects Thing Labs 8.9.2 with an active Bluetooth controller, kernel RFCOMM and `libssl.so.1.1`. It starts only with a private `/var/blood-thing/bridge.key`. This must be a regular file owned by the service user, with one link, mode 0600 and exactly 32 raw random bytes. The [host connector](../bridge/transport.py) uses the matching private `.local/radio.json` file. Keep both files out of shared archives and logs. A holder of the key can connect as the host.

1. The worker negotiates TLS 1.2 using only `PSK-AES256-GCM-SHA384` and identity `blood-thing-v1`. The handshake deadline is five seconds. The fixed identity is public. The key authenticates both peers. This static PSK suite has no forward secrecy.
2. After authentication the worker connects to `/tmp/blood-thing.sock`, verifies the local process owner and sends `HELLO\tBT\n`. The shell can reply `READY` followed by `OPEN`, or `BUSY` and close. The usual catalog and event stream then runs over TLS.
3. The host sends `PING` every four seconds. The shell replies `PONG`. The worker closes an idle tunnel after 15 seconds without authenticated incoming data. Outgoing frame statistics cannot extend the deadline.
4. Bluetooth has priority over a regular USB attachment. Set `BLOOD_THING_TRANSPORT=usb` when starting the host to force USB. A preempted peer receives `CLOSED` before disconnecting. The shell keeps rendering and handling local input between connections.

Restart the worker after rotating or removing a key to drop existing sessions. If Bluetooth cannot connect, use USB to check the service, key permissions and host Bluetooth access. Keep the key and adapter address private when sharing diagnostics.

## Developer checks

```sh
node scripts/build-radio.mjs
node --test scripts/test-radio.mjs
```

The build uses Zig and produces `.local/native-build/blood-radio` for ARM Linux hard float. The device binary accepts `--check` to load OpenSSL and validate the protocol and cipher settings without opening sockets or reading credentials.

The offline tests use a host C compiler and OpenSSL 3 on macOS or Linux. On macOS install OpenSSL with Homebrew. The fixture compiles out the Bluetooth listener, uses a private temporary key and passes an inherited socket pair to the real host TLS client. It checks authentication failures, data transfer, preemption and a shortened idle timeout. On a paired Mac, we verified an authenticated RFCOMM ping and reply, then observed the Bluetooth bridge take over an active USB session. The original phone service can close unrelated links. Native desktop mode disables that service at startup. The compatibility launcher temporarily stops it while using the radio.
