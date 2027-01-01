"""Relay TLS for one playback service through a paired USB session."""

import argparse
import asyncio
import contextlib
import ipaddress
import re
import signal
import socket
import struct
import sys

SUFFIXES = (
    "youtube.com",
    "youtube-nocookie.com",
    "ytimg.com",
    "googlevideo.com",
    "ggpht.com",
    "gstatic.com",
)
HEADER = struct.Struct("!cIH")
CHUNK, WINDOW = 16384, 65536


def domain(raw, service):
    host = raw.decode("ascii").lower()
    if len(host) > 253 or not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label) for label in host.split(".")
    ):
        raise ValueError()
    if service == "x":
        if host != "video.twimg.com":
            raise ValueError()
    elif service != "youtube" or not any(
        host == base or host.endswith("." + base) for base in SUFFIXES
    ):
        raise ValueError()
    return host


def public(address):
    ip = ipaddress.IPv4Address(address)
    if (
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_unspecified
        or ip.is_private
        or ip in ipaddress.ip_network("192.0.0.0/24")
        or ip in ipaddress.ip_network("192.88.99.0/24")
    ):
        raise ValueError()
    return str(ip)


class Cursor:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def take(self, count):
        if self.pos + count > len(self.data):
            raise ValueError()
        start = self.pos
        self.pos += count
        return self.data[start : self.pos]

    def field(self, size=2):
        return self.take(int.from_bytes(self.take(size), "big"))

    def more(self):
        return self.pos != len(self.data)


def client_hello(raw, host, service):
    """Wait for a TLS ClientHello, then require exactly one matching SNI."""
    payload = bytearray()
    pos = 0
    while True:
        if len(raw) < pos + 5:
            return False
        kind, version, length = struct.unpack_from("!BHH", raw, pos)
        if kind != 22 or version not in (0x301, 0x302, 0x303) or not 0 < length <= CHUNK:
            raise ValueError()
        pos += 5
        if len(raw) < pos + length:
            return False
        payload.extend(raw[pos : pos + length])
        pos += length
        if len(payload) >= 4 and len(payload) >= 4 + int.from_bytes(payload[1:4], "big"):
            break
    msg = Cursor(payload)
    if msg.take(1) != b"\x01":
        raise ValueError()
    hello = Cursor(msg.field(3))
    hello.take(34)
    hello.field(1)
    hello.field()
    hello.field(1)
    extensions = Cursor(hello.field())
    if hello.more():
        raise ValueError()
    found = False
    while extensions.more():
        kind, data = extensions.take(2), Cursor(extensions.field())
        if kind != b"\0\0":
            continue
        names = Cursor(data.field())
        if (
            found
            or data.more()
            or names.take(1) != b"\0"
            or domain(names.field(), service) != host
            or names.more()
        ):
            raise ValueError()
        found = True
    if not found:
        raise ValueError()
    return True


async def dial(host):
    loop = asyncio.get_running_loop()
    # Use an absolute DNS name, pin the selected numeric IPv4 address and never resolve twice.
    rows = await loop.getaddrinfo(host + ".", 443, family=socket.AF_INET, type=socket.SOCK_STREAM)
    addresses = list(dict.fromkeys(public(row[4][0]) for row in rows))
    for address in addresses[:3]:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.setblocking(False)
            await asyncio.wait_for(loop.sock_connect(s, (address, 443)), 4)
            if s.getpeername() != (address, 443):
                raise ValueError()
            result = await asyncio.open_connection(sock=s)
            s = None
            return result
        except (TimeoutError, OSError):
            continue
        finally:
            if s is not None:
                s.close()
    raise OSError()


class Stream:
    def __init__(self, session, tag, host):
        self.session, self.tag, self.host = session, tag, host
        self.incoming = asyncio.Queue(64)
        self.credit = WINDOW
        self.ready = asyncio.Event()
        self.task = asyncio.create_task(self.run())

    async def hello(self):
        raw = bytearray()
        while not client_hello(raw, self.host, self.session.service):
            raw.extend(await self.incoming.get())
            if len(raw) > WINDOW:
                raise ValueError()
        return raw

    async def upload(self, target):
        while True:
            target.write(await self.incoming.get())
            await target.drain()

    async def download(self, source):
        while True:
            if not self.credit:
                self.ready.clear()
                await self.ready.wait()
            data = await source.read(min(CHUNK, self.credit))
            if not data:
                break
            self.credit -= len(data)
            await self.session.send(b"D", self.tag, data)

    async def run(self):
        target = None
        tasks = []
        try:
            hello = await asyncio.wait_for(self.hello(), 10)
            source, target = await asyncio.wait_for(dial(self.host), 15)
            self.session.connected += 1
            target.write(hello)
            await target.drain()
            tasks = [
                asyncio.create_task(self.upload(target)),
                asyncio.create_task(self.download(source)),
            ]
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        except (TimeoutError, ValueError, OSError):
            self.session.failed += 1
        finally:
            if target:
                target.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if self.session.streams.pop(self.tag, None) is self:
                with contextlib.suppress(OSError):
                    await self.session.send(b"X", self.tag)


class Session:
    def __init__(self, writer, service):
        self.service = service
        self.writer, self.streams = writer, {}
        self.connected = self.failed = 0
        self.latest = 0

    async def send(self, op, tag, data=b""):
        self.writer.write(HEADER.pack(op, tag, len(data)) + data)
        await self.writer.drain()

    async def frame(self, op, tag, data):
        if not tag:
            raise ValueError()
        if op == b"O":
            if len(self.streams) >= 32 or tag <= self.latest:
                raise ValueError()
            self.latest = tag
            self.streams[tag] = Stream(self, tag, domain(data, self.service))
            return
        stream = self.streams.get(tag)
        if stream is None:
            return
        if op == b"D" and data and not stream.incoming.full():
            stream.incoming.put_nowait(data)
        elif op == b"W" and len(data) == 4:
            credit = int.from_bytes(data, "big")
            if not 0 < credit <= WINDOW - stream.credit:
                raise ValueError()
            stream.credit += credit
            stream.ready.set()
        elif (op == b"X" and not data) or op == b"D":
            self.streams.pop(tag)
            stream.task.cancel()
            if op == b"D":
                await self.send(b"X", tag)
        else:
            raise ValueError()

    async def serve(self, reader):
        try:
            ready = await asyncio.wait_for(reader.readexactly(HEADER.size), 10)
            if ready != HEADER.pack(b"R", int(self.service == "x"), 0):
                raise ValueError()
            print("Ready on device loopback port 3129", flush=True)
            while True:
                op, tag, count = HEADER.unpack(await reader.readexactly(HEADER.size))
                if count > CHUNK:
                    raise ValueError()
                await self.frame(op, tag, await reader.readexactly(count))
        finally:
            tasks = [s.task for s in self.streams.values()]
            self.streams.clear()
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            print(f"Connected {self.connected}, failed {self.failed}", flush=True)


async def run(args):
    # The parent launcher terminates us when the user exits playback.
    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
    cmd = [args.adb, "-s", args.serial]
    cmd += ["shell", "-e", "none", "stty raw -echo && exec " + args.path]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await Session(proc.stdin, args.service).serve(proc.stdout)
    finally:
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 2)
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.terminate()
            await proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", help="absolute device path of the matching tunnel")
    parser.add_argument("--service", required=True, choices=["youtube", "x"])
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}", args.serial):
        parser.error("expected a paired USB serial")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", args.path) or ".." in args.path.split("/"):
        parser.error("expected absolute device path with no spaces or traversal")
    try:
        asyncio.run(run(args))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except (TimeoutError, OSError, ValueError, EOFError):
        sys.exit("USB session ended or endpoint unavailable")
