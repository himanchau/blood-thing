"""Offline checks only. OpenSSL produces the ClientHello in memory."""

import asyncio
import ssl
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import tunnel


def hello(host):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    out = ssl.MemoryBIO()
    conn = ctx.wrap_bio(ssl.MemoryBIO(), out, server_hostname=host)
    try:
        conn.do_handshake()
    except ssl.SSLWantReadError:
        pass
    return out.read()


class Checks(unittest.TestCase):
    def test_both_device_parsers(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(dir=here) as tmp:
            parser = Path(tmp) / "parser"
            for service in ("X", "YOUTUBE"):
                subprocess.run(
                    ["cc", "-DSERVICE_" + service, here / "test.c", "-o", parser], check=True
                )
                subprocess.run([parser], check=True)

    def test_service_boundaries(self):
        exact = "video.twimg.com"
        self.assertEqual(tunnel.domain(exact.upper().encode(), "x"), exact)
        for name in (
            exact + ".invalid",
            "extra." + exact,
            "twimg.com",
            "youtube.com",
            "i.ytimg.com",
        ):
            with self.assertRaises(ValueError):
                tunnel.domain(name.encode(), "x")
        with self.assertRaises(ValueError):
            tunnel.domain(exact.encode(), "youtube")
        raw = hello(exact)
        self.assertTrue(tunnel.client_hello(raw, exact, "x"))
        with self.assertRaises(ValueError):
            tunnel.client_hello(raw, exact, "youtube")

    def test_names(self):
        for name in tunnel.SUFFIXES:
            for prefix in ("", "WWW.", "a-b.1."):
                self.assertEqual(
                    tunnel.domain((prefix + name).encode(), "youtube"), prefix.lower() + name
                )
        for bad in (
            "",
            "127.0.0.1",
            "evil.test",
            "youtube.com.evil",
            "-a.youtube.com",
            "x..youtube.com",
            "youtube.com:443",
            "youtube.com.",
            "*.youtube.com",
            "x\0.youtube.com",
            "badyoutube.com",
            "youtube.com@127.0.0.1",
            "a" * 64 + ".youtube.com",
        ):
            with self.assertRaises(ValueError):
                tunnel.domain(bad.encode(), "youtube")

    def test_ipv4(self):
        self.assertEqual(tunnel.public("8.8.8.8"), "8.8.8.8")
        for bad in (
            "127.0.0.1",
            "::1",
            "::ffff:192.168.1.1",
            "localhost",
            "0.0.0.0",
            "169.254.169.254",
            "10.0.0.1",
            "172.16.0.1",
            "192.168.1.1",
            "192.0.0.6",
            "224.0.0.1",
            "100.64.0.1",
            "192.0.2.1",
            "198.18.1.1",
            "255.255.255.255",
        ):
            with self.assertRaises(ValueError):
                tunnel.public(bad)

    def test_clienthello(self):
        h = "www.youtube.com"
        raw = hello(h)
        self.assertTrue(tunnel.client_hello(raw, h, "youtube"))
        self.assertFalse(tunnel.client_hello(raw[:8], h, "youtube"))
        for bad in (b"GET / HTTP/1.1", hello("youtube.com"), hello("evil.test"), hello(None)):
            with self.assertRaises(ValueError):
                tunnel.client_hello(bad, h, "youtube")


class Buffer:
    def __init__(self):
        self.data = []

    def write(self, data):
        self.data.append(data)

    async def drain(self):
        pass

    def close(self):
        pass


class StreamChecks(unittest.IsolatedAsyncioTestCase):
    async def test_mismatched_endpoint(self):
        for service, wrong_tag in (("x", 0), ("youtube", 1)):
            reader = asyncio.StreamReader()
            reader.feed_data(tunnel.HEADER.pack(b"R", wrong_tag, 0))
            reader.feed_eof()
            with self.assertRaises(ValueError):
                await tunnel.Session(Buffer(), service).serve(reader)

    async def test_frames(self):
        writer = Buffer()
        session = tunnel.Session(writer, "youtube")
        peers = {}

        async def fake(host):
            peers[host] = (asyncio.StreamReader(), Buffer())
            return peers[host]

        async def until(condition):
            for _ in range(100):
                if condition():
                    return
                await asyncio.sleep(0)
            self.fail("No response")

        with patch("tunnel.dial", fake):
            for tag, host in enumerate(("www.youtube.com", "www.ytimg.com"), 1):
                await session.frame(b"O", tag, host.encode())
                raw = hello(host)
                await session.frame(b"D", tag, raw[:12])
                await session.frame(b"D", tag, raw[12:])
                await until(lambda host=host: host in peers and peers[host][1].data)
                self.assertEqual(peers[host][1].data[0], raw)
                peers[host][0].feed_data(b"a" * (tunnel.WINDOW + 128))
                await until(lambda tag=tag: not session.streams[tag].credit)
            self.assertEqual(len(writer.data), 8)
            for tag, host in enumerate(peers, 1):
                await session.frame(b"W", tag, tunnel.WINDOW.to_bytes(4, "big"))
                peers[host][0].feed_eof()
                await until(lambda tag=tag: tag not in session.streams)
                self.assertEqual(tunnel.HEADER.unpack_from(writer.data[-2]), (b"D", tag, 128))
                self.assertEqual(tunnel.HEADER.unpack_from(writer.data[-1]), (b"X", tag, 0))
            await session.frame(b"O", 3, b"www.youtube.com")
            await session.frame(b"D", 3, hello("googlevideo.com"))
            await until(lambda: 3 not in session.streams)
            self.assertEqual(session.connected, 2)
            self.assertEqual(session.failed, 1)


if __name__ == "__main__":
    unittest.main()
