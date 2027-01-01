"""ADB stdio and authenticated RFCOMM. One active session per paired display."""

import asyncio
import hashlib
import json
import os
import re
import socket
import ssl
import stat
import subprocess
import sys
import time
from pathlib import Path

from bridge.session import Session

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / ".local"
CIPHER = "PSK-AES256-GCM-SHA384"
MODES = {"offline", "USB", "Bluetooth"}
ATTACH = (
    "cd /var/blood-thing/current && test -S /tmp/blood-thing.sock && stty raw -echo && "
    "export LD_LIBRARY_PATH=. && exec ./blood-thing --attach"
)


def fingerprint(serial):
    return hashlib.sha256(serial.encode()).hexdigest()


def installed(serial):
    try:
        return (LOCAL / "standalone").read_text().strip() == fingerprint(serial)
    except OSError:
        return False


def credentials(serial, path=LOCAL / "radio.json"):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_size > 4096
        or os.name != "nt"
        and (info.st_uid != os.getuid() or info.st_mode & 0o077)
    ):
        raise ValueError("Unsafe radio file permissions")
    config = json.loads(path.read_bytes())
    if (
        config["unit"] != fingerprint(serial)
        or not re.fullmatch("(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", config["address"])
        or not re.fullmatch("[0-9a-f]{64}", config["key"])
    ):
        raise ValueError("Incorrect Bluetooth credentials")
    return config["address"], bytes.fromhex(config["key"])


class Radio:
    """OpenSSL TLS 1.2 PSK over a byte pipe. Never send plaintext on RFCOMM."""

    def __init__(self, key):
        if len(key) != 32 or not getattr(ssl, "HAS_PSK", False):
            raise ValueError("Bluetooth requires Python 3.13+ with OpenSSL PSK support")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        # The only negotiated cipher authenticates via the paired secret, not a certificate.
        ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.set_ciphers(CIPHER)
        ctx.set_psk_client_callback(lambda hint: ("blood-thing-v1", key))
        self.incoming, self.outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
        self.tls = ctx.wrap_bio(self.incoming, self.outgoing)

    async def handshake(self, proc):
        while True:
            try:
                self.tls.do_handshake()
            except ssl.SSLWantReadError:
                proc.stdin.write(self.outgoing.read())
                await proc.stdin.drain()
                data = await proc.stdout.read(16384)
                if not data:
                    raise ConnectionError("Bluetooth disconnected")
                self.incoming.write(data)
            else:
                proc.stdin.write(self.outgoing.read())
                if self.tls.version() != "TLSv1.2" or self.tls.cipher()[0] != CIPHER:
                    raise ConnectionError("Unexpected Bluetooth cipher")
                return

    def encode(self, data):
        while data:
            data = data[self.tls.write(data) :]
        return self.outgoing.read()

    def decode(self, data):
        if data:
            self.incoming.write(data)
        while True:
            try:
                chunk = self.tls.read(16384)
            except ssl.SSLWantReadError:
                return
            if not chunk:
                raise ConnectionError("TLS stream closed")
            yield chunk


class Busy(RuntimeError):
    pass


class Lease:
    """Only automatic owners yield to a manual connection. Never signal another PID."""

    def __init__(self, serial, automatic, stop, home=None):
        directory = (home or Path.home()) / ".blood-thing"
        directory.mkdir(mode=0o700, exist_ok=True)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or (
            os.name != "nt" and (info.st_uid != os.getuid() or info.st_mode & 0o022)
        ):
            raise RuntimeError("Unsafe native session directory")
        self.path = directory / (fingerprint(serial)[:16] + ".sock")
        self.automatic, self.stop = automatic, stop
        self.server = self.pending = self.lock = None
        self.watchers = set()
        self.mode = "offline"

    async def acquire(self):
        if os.name == "nt":
            import msvcrt

            self.lock = self.path.with_suffix(".lock").open("a+b")
            self.lock.seek(0)
            try:
                msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                self.lock.close()
                raise Busy from exc
            return
        if self.path.exists():
            try:
                reader, writer = await asyncio.open_unix_connection(self.path)
            except ConnectionRefusedError:
                info = self.path.lstat()
                if not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid():
                    raise Busy
                self.path.unlink()
            except FileNotFoundError:
                pass
            else:
                try:
                    writer.write(b"probe" if self.automatic else b"manual")
                    if await asyncio.wait_for(reader.read(32), 8) != b"released":
                        raise Busy
                finally:
                    writer.close()
        # Pre-bind so asyncio cannot unlink another user's active socket.
        sock = socket.socket(socket.AF_UNIX)
        try:
            sock.bind(str(self.path))
            self.inode = self.path.stat().st_ino
            self.server = await asyncio.start_unix_server(self.client, sock=sock)
        except OSError as exc:
            sock.close()
            raise Busy from exc

    async def client(self, reader, writer):
        try:
            command = await asyncio.wait_for(reader.read(32), 9)
            if command == b"watch" and len(self.watchers) < 8:
                self.watchers.add(writer)
                writer.write((self.mode + "\n").encode())
                await reader.read(1)
            elif command == b"manual" and self.automatic and self.pending is None:
                self.pending = writer
                self.stop.set()
            else:
                writer.write(b"busy")
        except (OSError, TimeoutError):
            pass
        finally:
            self.watchers.discard(writer)
            if writer is not self.pending:
                writer.close()

    def publish(self, mode):
        if mode not in MODES or mode == self.mode:
            return
        self.mode = mode
        for writer in self.watchers:
            if writer.transport.get_write_buffer_size() > 1024:
                writer.close()
            else:
                writer.write((mode + "\n").encode())

    async def follow(self, report):
        reader, writer = await asyncio.open_unix_connection(self.path, limit=32)
        try:
            writer.write(b"watch")
            while data := await reader.readline():
                mode = data.decode("ascii").strip()
                if mode not in MODES:
                    break
                report(mode, "external")
        finally:
            writer.close()

    async def release(self):
        if self.lock:
            self.lock.close()
        if self.server:
            self.server.close()
            for writer in self.watchers:
                writer.close()
            try:
                if self.path.lstat().st_ino == self.inode:
                    self.path.unlink()
            except FileNotFoundError:
                pass
            if self.pending:
                self.pending.write(b"released")
                self.pending.close()
            await self.server.wait_closed()


class Peer:
    def __init__(self, hub, kind, args, radio=None):
        self.hub, self.kind, self.args, self.radio = hub, kind, args, radio
        self.last = self.ping = time.monotonic()
        self.proc = self.session = None
        self.task = asyncio.create_task(self.run())

    def send(self, record):
        if self.hub.current is not self or not self.proc:
            return
        try:
            if self.proc.stdin.transport.get_write_buffer_size() > 1024 * 1024:
                raise ConnectionError("Bridge write queue is full")
            data = record.encode()
            self.proc.stdin.write(self.tls.encode(data) if self.tls else data)
        except (OSError, RuntimeError):
            self.task.cancel()

    def receive(self, text):
        if text == "READY" and not self.session:
            self.hub.ready(self)
        elif text in ("BUSY", "CLOSED"):
            raise ConnectionError("Device disconnected")
        elif self.hub.current is self:
            if text == "PONG":
                self.last = time.monotonic()
            elif text == "EXITING":
                self.hub.stop.set()
            else:
                self.session.receive(text)

    async def run(self):
        env = os.environ.copy()
        try:
            self.tls = Radio(self.radio[1]) if self.radio else None
            if self.radio:
                env["BLOOD_THING_RADIO_ADDRESS"] = self.radio[0]
            self.proc = await asyncio.create_subprocess_exec(
                *self.args,
                env=env,
                cwd=ROOT,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            if self.tls:
                await self.tls.handshake(self.proc)
            pending = b""
            # The server can coalesce READY and the last handshake record.
            # Drain buffered plaintext before waiting on the pipe again.
            raw = b""
            while True:
                for chunk in self.tls.decode(raw) if self.tls else (raw,):
                    pending += chunk
                    while b"\n" in pending:
                        message, pending = pending.split(b"\n", 1)
                        if len(message) > 4096:
                            raise ValueError("Oversized device record")
                        self.receive(message.rstrip(b"\r").decode())
                    if len(pending) > 4096:
                        raise ValueError("Oversized device record")
                raw = await self.proc.stdout.read(16384)
                if not raw:
                    return
        except (OSError, ValueError):
            pass
        finally:
            self.hub.drop(self)
            if self.proc and self.proc.returncode is None:
                try:
                    self.proc.kill()
                except ProcessLookupError:
                    pass
                await self.proc.wait()


class Hub:
    """Race paired USB and Bluetooth. Prefer authenticated Bluetooth once ready."""

    def __init__(self, catalog, adb, serial, stop, publish, factory=Session):
        self.catalog, self.adb, self.serial = catalog, adb, serial
        self.stop, self.publish, self.factory = stop, publish, factory
        self.peers = {}
        self.retry = {"USB": 0, "Bluetooth": 0}
        self.current = self.radio = None
        self.force = os.environ.get("BLOOD_THING_TRANSPORT") == "usb"
        if not self.force:
            try:
                self.radio = credentials(serial)
                if self.radio and not getattr(ssl, "HAS_PSK", False):
                    self.radio = None
                    print(
                        "Bluetooth requires Python 3.13+ with OpenSSL PSK support · using USB",
                        flush=True,
                    )
            except (OSError, KeyError, TypeError, ValueError):
                print("Bluetooth credentials unavailable · using USB", flush=True)

    def drop(self, peer):
        if self.peers.get(peer.kind) is not peer:
            return
        del self.peers[peer.kind]
        self.retry[peer.kind] = time.monotonic() + (3 if peer.kind == "USB" else 14)
        if self.current is peer:
            self.current = None
            peer.session.dispose()
            self.publish("offline")
            if peer.kind == "Bluetooth":
                self.retry["USB"] = 0

    def ready(self, peer):
        if self.current and self.current.kind == "Bluetooth":
            raise ConnectionError("Wireless took over")
        if peer.kind == "Bluetooth" and "USB" in self.peers:
            previous = self.peers["USB"]
            if self.current is previous:
                previous.session.dispose()
                self.current = None
            previous.task.cancel()
        self.current = peer
        peer.ping = peer.last = time.monotonic()
        peer.session = self.factory(self.catalog, peer.send, peer.kind)
        peer.session.reset(self.catalog)
        peer.session.tick()
        self.publish(peer.kind)

    def update(self, catalog):
        self.catalog = catalog
        if self.current:
            self.current.session.reset(catalog)

    def step(self):
        now = time.monotonic()
        for peer in self.peers.values():
            timeout = (
                12.5 if peer is self.current else 45 if sys.platform == "darwin" else 11
            )
            if now - peer.last > timeout:
                peer.task.cancel()
            elif peer is self.current:
                if now - peer.ping >= 4:
                    peer.ping = now
                    peer.send("PING\n")
                peer.session.tick()
        if self.current and self.current.kind == "Bluetooth":
            return
        if (
            self.radio
            and "Bluetooth" not in self.peers
            and now >= self.retry["Bluetooth"]
        ):
            args = (
                [LOCAL / "rfcomm-mac"]
                if sys.platform == "darwin"
                else [sys.executable, "-I", "-B", ROOT / "bridge/rfcomm.py"]
            )
            self.peers["Bluetooth"] = Peer(self, "Bluetooth", args, self.radio)
        if not self.current and "USB" not in self.peers and now >= self.retry["USB"]:
            command = ATTACH + (" --force-usb" if self.force else "")
            self.peers["USB"] = Peer(
                self, "USB", [self.adb, "-s", self.serial, "shell", command]
            )

    async def shutdown(self):
        tasks = [peer.task for peer in self.peers.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
