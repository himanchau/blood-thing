"""Offline protocol, media and transport tests. Never access a real paired device."""

import asyncio
import base64
import ctypes.util
import json
import os
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.spotify.artwork import cover, pixels
from apps.video.cast import frames, take_url
from apps.video.mirror import packets, player_pid
from bridge.session import (
    Session,
    card_record,
    pack_catalog,
    snapshot_records,
    switcher_page,
)
from bridge.transport import Busy, Hub, Lease, Peer, Radio, credentials, fingerprint
from installer.standalone import check_bundle
from scripts.native import attach, read_catalog

TICKET = {
    "count": 1,
    "id": "q-1",
    "source": "Codex",
    "prompt": "Which target?",
    "choices": ["USB", "Simulator"],
}


def frame(app, item="one", live=True, **fields):
    return {
        "app": app,
        "item": dict(id=item, title=item, **fields),
        "live": live,
        "count": 2,
        "index": 0 if item == "one" else 1,
    }


def catalog(**overrides):
    apps = json.loads((ROOT / "installer/bundle/apps.json").read_bytes())
    cfg = json.loads((ROOT / "blood-thing.json").read_bytes())
    return pack_catalog(apps, {**cfg, **overrides})


async def settle():
    for _ in range(4):
        await asyncio.sleep(0)


class Records(unittest.TestCase):
    def test_verified_bundle_and_record_parity(self):
        data = check_bundle(include_apps=True)
        with patch.dict(os.environ, {"BLOOD_THING_STRANDS": "16"}):
            self.assertEqual(
                read_catalog(ROOT / "blood-thing.json", data).data.encode(),
                data["catalog.tsv"],
            )
        custom = catalog(
            disabled=["inbox"], presets=["mac", "spotify", "video", "relay"]
        )
        self.assertEqual(custom.ids[:2], ["mac", "spotify"])
        self.assertNotIn("inbox", custom.ids)
        self.assertEqual(
            card_record(TICKET), "C\t1\tq-1\tCodex\tWhich target?\tUSB\tSimulator\t\t\n"
        )

    def test_reject_invalid_config_and_ticket_fields(self):
        for override in (
            {"disabled": ["mac"]},
            {"disabled": ["not-installed"]},
            {"holdMs": True},
            {"refreshMs": 1},
            {"dragPixels": 2},
            {"accent": "#abc"},
            {"steps": {"relay": 0}},
            {"keys": {"F12": "unknown"}},
            {"presets": ["mac", "mac", "video", "relay"]},
        ):
            with self.assertRaises(ValueError):
                catalog(**override)
        for override in (
            {"choices": ["é" * 19]},
            {"choices": []},
            {"id": "a\nEND"},
            {"count": 13},
        ):
            with self.assertRaises(ValueError):
                card_record({**TICKET, **override})

    def test_cover_bmp_and_origin(self):
        with self.assertRaises(ValueError):
            cover("https://example.invalid/image/" + "f" * 40)
        bmp = bytearray(54 + 144 * 144 * 3)
        bmp[:2] = b"BM"
        struct.pack_into("<I", bmp, 10, 54)
        struct.pack_into("<iiHHI", bmp, 18, 144, 144, 1, 24, 0)
        bmp[54 + 143 * 144 * 3 + 2] = 255
        self.assertEqual(pixels(bmp)[:2], b"\x00\xf8")
        with self.assertRaises(ValueError):
            pixels(bmp[:60])

    def test_switcher_and_video_records(self):
        icon = base64.b64encode(b"a" * 4608).decode()
        page = switcher_page({"app": "mac", "icons": [icon, "", icon]})
        self.assertEqual(page["volume"], 2)
        self.assertEqual(page["bytes"][:192], b"a" * 96 + bytes(96))
        self.assertEqual(
            player_pid({"processIdentifier": 123, "mediaType": "audio"}), 0
        )
        self.assertEqual(
            player_pid(
                {
                    "processIdentifier": 123,
                    "mediaType": "kMRMediaRemoteNowPlayingInfoTypeVideo",
                }
            ),
            123,
        )
        self.assertIn("V\t3072\t4000\t", packets("a" * 4000))
        with self.assertRaises(ValueError):
            packets("a" * 87388)

    def test_switcher_grid_packing_and_limits(self):
        tiles = [base64.b64encode(bytes([i + 1]) * 2592).decode() for i in range(14)]
        page = switcher_page({"app": "mac", "icons": tiles})
        self.assertTrue(page["id"].startswith("icons-g-"))
        self.assertEqual(len(page["bytes"]), 41472)
        for i in range(14):
            start = ((i // 4) * 144 + (i % 4)) * 72
            self.assertEqual(page["bytes"][start : start + 72], bytes([i + 1]) * 72)
        volume = switcher_page({"app": "mac", "icons": tiles[:-1] + [""]})
        self.assertNotEqual(page["id"], volume["id"])
        self.assertEqual(volume["volume"], 14)
        large = base64.b64encode(b"x" * 4608).decode()
        for bad in [tiles + [""], [large] * 8, [tiles[0], large], [large, tiles[0]]]:
            with self.assertRaises(ValueError):
                switcher_page({"app": "mac", "icons": bad})

    def test_private_radio_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "radio.json"
            path.write_text(
                json.dumps(
                    {
                        "unit": fingerprint("unit-one"),
                        "address": "12:34:56:78:9A:BC",
                        "key": "01" * 32,
                    }
                )
            )
            path.chmod(0o600)
            self.assertEqual(credentials("unit-one", path)[1], b"\x01" * 32)
            with self.assertRaises(ValueError):
                credentials("unit-two", path)
            if os.name != "nt":
                path.chmod(0o644)
                with self.assertRaises(ValueError):
                    credentials("unit-one", path)

    def test_menu_never_launches_temporary_deck(self):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "scripts/native.py", "--menu", "other"],
            cwd=ROOT,
            env={**os.environ, "BLOOD_THING_BUNDLE": "1"},
            capture_output=True,
            timeout=5,
            check=True,
        )
        self.assertEqual(result.stdout.strip(), b"DASH\towned\tunpaired")


class Protocol(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.calls, self.sent = [], []
        self.reply, self.inbox = {}, TICKET
        self.session = Session(catalog(), self.sent.append, fetch=self.fetch)
        self.addCleanup(self.session.dispose)
        self.session.tick()
        await settle()

    async def fetch(self, path, body=None):
        self.calls.append((path, body))
        if path == "/boot":
            return {"native": True}
        value = (
            self.reply.get(body["action"], self.inbox)
            if path == "/inbox"
            else self.reply.get(body["action"], frame(body["app"]))
        )
        if isinstance(value, Exception):
            raise value
        return await value if asyncio.isfuture(value) else value

    async def open(self, app):
        self.session.receive("OPEN\t" + app)
        await settle()

    def actions(self):
        return [body for _, body in self.calls if body and body["action"] != "read"]

    async def test_answer_once_and_discard_pending_poll(self):
        self.session.tick()
        await settle()
        self.assertEqual(self.sent.count(card_record(TICKET)), 1)
        for payload in ("wrong\t1", "q-1\t2", "q-1\t-1", "q-1\t01"):
            self.session.receive("ANSWER\t" + payload)
        self.assertFalse(self.actions())
        poll = self.inbox = asyncio.Future()
        self.session.tick()
        await settle()
        self.reply["answer"] = {"count": 0, "status": "answered"}
        self.session.receive("ANSWER\tq-1\t1")
        self.session.receive("ANSWER\tq-1\t0")
        await settle()
        poll.set_result(TICKET)
        await settle()
        self.session.receive("ANSWER\tq-1\t1")
        await settle()
        self.assertEqual(
            self.actions(), [{"action": "answer", "id": "q-1", "index": 1}]
        )
        self.assertIn("N\tAnswer sent\n", self.sent)

    async def test_reset_discards_answer_in_flight(self):
        answer = self.reply["answer"] = asyncio.Future()
        self.session.receive("ANSWER\tq-1\t1")
        await settle()
        self.session.reset(catalog())
        answer.set_result({"count": 0, "status": "answered"})
        await settle()
        self.assertNotIn("N\tAnswer sent\n", self.sent)

    async def test_local_apps_and_forged_selection_cannot_run_actions(self):
        for app in ("snake", "missing", "relay/other"):
            await self.open(app)
            self.session.receive(f"EVENT\t{app}\t1\t2\t0\tone")
        self.assertNotIn("/input", [path for path, _ in self.calls])
        await self.open("relay")
        for bad in (
            "mac\t1\t2\t0\tone",
            "relay\t2\t2\t0\tother",
            "relay\t3\t99\t0\tone",
            "relay\t4\t1\t101\tone",
        ):
            self.session.receive("EVENT\t" + bad)
        await settle()
        self.assertFalse(self.actions())
        self.session.receive("EVENT\trelay\t5\t2\t0\tone")
        await settle()
        self.assertEqual(
            self.actions(),
            [
                {
                    "action": "press",
                    "app": "relay",
                    "delta": 0,
                    "live": True,
                    "selected": "one",
                }
            ],
        )

    async def test_stale_reply_and_demo_do_not_activate_controls(self):
        old = self.reply["read"] = asyncio.Future()
        await self.open("relay")
        self.reply["read"] = frame("mac", live=False)
        await self.open("mac")
        old.set_result(frame("relay"))
        await settle()
        self.session.receive("EVENT\tmac\t1\t2\t0\tone")
        await settle()
        self.assertFalse(self.actions())
        self.assertFalse(any(m.startswith("D\t") for m in self.sent))

    async def test_turn_stales_queued_press(self):
        await self.open("relay")
        self.reply["turn"] = frame("relay", "two")
        self.session.receive("EVENT\trelay\t1\t1\t1\tone")
        self.session.receive("EVENT\trelay\t2\t2\t0\tone")
        await settle()
        self.assertEqual([a["action"] for a in self.actions()], ["turn"])
        self.assertTrue(any(m.startswith("D\trelay\t2\t1\t") for m in self.sent))

    async def test_turn_burst_can_follow_cursor(self):
        await self.open("relay")
        self.reply["turn"] = frame("relay", "two")
        for seq in ("1", "2"):
            self.session.receive(f"EVENT\trelay\t{seq}\t1\t1\tone")
        await settle()
        self.assertEqual([a["selected"] for a in self.actions()], ["one", "two"])

    async def test_disconnect_discards_pending_actions(self):
        await self.open("relay")
        old = self.reply["turn"] = asyncio.Future()
        self.session.receive("EVENT\trelay\t1\t1\t1\tone")
        self.session.receive("EVENT\trelay\t2\t2\t0\tone")
        await settle()
        self.inbox = ConnectionError()
        self.session.tick()
        await settle()
        old.set_result(frame("relay"))
        self.session.receive("ANSWER\tq-1\t0")
        await settle()
        self.assertIn("S\t0\n", self.sent)
        self.assertEqual([a["action"] for a in self.actions()], ["turn"])

    async def test_inbox_disabled_and_grid_suspend(self):
        self.session.reset(catalog(disabled=["inbox"]))
        self.session.tick()
        await settle()
        self.assertEqual(self.calls[-1][0], "/boot")
        await self.open("relay")
        self.session.receive("COVER")
        self.session.last_read = 0
        self.session.tick()
        await settle()
        self.assertEqual(sum(path == "/input" for path, _ in self.calls), 1)

    async def test_grid_transfer_cancels_stale_page_on_swap(self):
        def grid(n):
            icon = base64.b64encode(bytes([n]) * 2592).decode()
            return {**frame("mac"), "icons": [icon] * 14, "count": 28, "index": n * 14}

        self.session.receive("CAP\tMEDIA1")
        self.session.receive("CAP\tGRID14")
        self.reply["read"] = grid(0)
        await self.open("mac")
        self.assertTrue(self.calls[-1][1]["grid14"])
        self.assertTrue(any(m.startswith("ART\ticons-g-") for m in self.sent))
        boundary = len(self.sent)
        second = grid(1)
        self.session.publish(second, 1)
        await asyncio.gather(*self.session.tasks)
        blocks = [m.split("\t") for m in self.sent[boundary:] if m.startswith("ART\t")]
        self.assertEqual([int(b[2]) for b in blocks], list(range(0, 41472, 1728)))
        self.assertEqual({b[1] for b in blocks}, {switcher_page(second)["id"]})

    async def test_spotify_merge_and_capabilities(self):
        song = frame("spotify", transport=True, dial="seek", status_hint=True)
        self.reply.update(read=song, turn=song, hold=song)
        await self.open("spotify")
        self.assertTrue(self.calls[-1][1]["opening"])
        self.assertEqual(self.sent[-1].split("\t")[17], "2")
        self.session.receive("CAP\tMEDIA1")
        self.session.receive("CAP\tHINTS1")
        for seq, code in enumerate([1, 1, 3, 1], 1):
            self.session.receive(f"EVENT\tspotify\t{seq}\t{code}\t1\tone")
        await settle()
        self.assertEqual(
            [(a["action"], a["delta"]) for a in self.actions()],
            [("turn", 2), ("hold", 1), ("turn", 1)],
        )
        self.assertEqual(self.sent[-1].split("\t")[17], "66")

    async def test_snapshot_and_cover(self):
        song = frame("spotify", transport=True, artwork="fixture")
        self.reply["read"] = song
        with patch("bridge.session.cover", return_value=bytes(41472)):
            data = await snapshot_records(catalog(), "spotify", self.fetch)
            self.assertEqual(data.count("ART\t"), 24)
            await self.open("spotify")
            self.assertFalse(any(s.startswith("ART") for s in self.sent))
            self.session.receive("CAP\tMEDIA1")
            self.session.publish(song, 2)
            await asyncio.sleep(0.04)
            self.session.receive("COVER")
            count = len(self.sent)
            await asyncio.sleep(0.06)
            self.assertEqual(len(self.sent), count)

    async def test_cast_requires_a_live_panel_and_cancels_on_cover(self):
        with patch("bridge.session.Cast") as cast, patch("bridge.session.Mirror") as mirror:
            self.session.receive("CAST\tSTART")
            cast.assert_not_called()
            self.reply["read"] = frame("video", "media")
            await self.open("video")
            self.session.receive("CAST\tSTART\thttps://example.com/")
            cast.assert_not_called()
            self.session.receive("CAST\tSTART")
            cast.assert_called_once()
            mirror.assert_not_called()
            self.session.receive("MIRROR\tACK")
            cast.return_value.ack.assert_called_once()
            self.session.receive("COVER")
            cast.return_value.stop.assert_called_once()

    async def test_rolling_clip_is_not_truncated_after_five_minutes(self):
        r = asyncio.StreamReader()
        r.feed_data(b"DKIF" + bytes(4) + b"VP80" + bytes(20)
                    + (struct.pack("<IQ", 3, 0) + b"abc") * 9000)
        r.feed_eof()
        self.assertEqual(len([f async for f in frames(r, rolling=True)]), 9000)

    async def test_one_use_local_url_and_bounded_ivf_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cast.url"
            for link in ("file:///tmp/x", "https://user@host/path", "https://host/\noption"):
                path.write_text(link)
                path.chmod(0o600)
                with self.assertRaises(ValueError):
                    take_url(path)
            url = "https://example.com/test.mp4?time=2"
            path.write_text(url)
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                take_url(path)
            path.chmod(0o600)
            self.assertEqual(take_url(path), url)
            self.assertFalse(path.exists())
        for size in (3, 4, 65536):
            r = asyncio.StreamReader()
            r.feed_data(b"DKIF" + bytes(4) + b"VP80" + bytes(20)
                        + struct.pack("<IQ", size, 0) + b"abc")
            r.feed_eof()
            if size == 3:
                self.assertEqual([f async for f in frames(r)], [b"abc"])
            else:
                with self.assertRaises((ValueError, asyncio.IncompleteReadError)):
                    await anext(frames(r))

    async def test_video_capture_requires_live_physical_request_and_stops(self):
        with patch("bridge.session.Mirror") as mirror:
            self.session.receive("MIRROR\tSTART")
            mirror.assert_not_called()
            self.reply["read"] = frame("video", "media")
            await self.open("video")
            self.session.receive("MIRROR\tSTART")
            mirror.assert_called_once()
            self.session.receive("MIRROR\tACK")
            mirror.return_value.ack.assert_called_once()
            self.session.receive("COVER")
            mirror.return_value.stop.assert_called_once()


class Transport(unittest.IsolatedAsyncioTestCase):
    @unittest.skipIf(os.name == "nt", "macOS and Unix session socket")
    async def test_manual_lease_takes_over_auto_but_not_manual(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            stop = asyncio.Event()
            auto = Lease("sample", True, stop, Path(tmp))
            await auto.acquire()
            auto.publish("Bluetooth")
            reader, writer = await asyncio.open_unix_connection(auto.path)
            writer.write(b"watch")
            self.assertEqual(await reader.readline(), b"Bluetooth\n")
            auto.publish("USB")
            self.assertEqual(await reader.readline(), b"USB\n")
            writer.close()
            await writer.wait_closed()
            manual = Lease("sample", False, asyncio.Event(), Path(tmp))
            claim = asyncio.create_task(manual.acquire())
            await asyncio.wait_for(stop.wait(), 2)
            await auto.release()
            await claim
            try:
                with self.assertRaises(Busy):
                    await Lease("sample", False, asyncio.Event(), Path(tmp)).acquire()
            finally:
                await manual.release()

    @unittest.skipUnless(
        getattr(ssl, "HAS_PSK", False), "Python/OpenSSL PSK unavailable"
    )
    async def test_tls_psk_interoperability_and_wrong_key(self):
        key = os.urandom(32)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.set_ciphers("PSK-AES256-GCM-SHA384")
        expected_peer = "blood-thing-v1"
        ctx.set_psk_server_callback(
            lambda identity: key if identity == expected_peer else b""
        )
        for secret in (key, os.urandom(32)):
            radio = Radio(secret)
            incoming, outgoing = ssl.MemoryBIO(), ssl.MemoryBIO()
            server = ctx.wrap_bio(incoming, outgoing, server_side=True)
            try:
                for _ in range(10):
                    try:
                        radio.tls.do_handshake()
                    except ssl.SSLWantReadError:
                        pass
                    incoming.write(radio.outgoing.read())
                    try:
                        server.do_handshake()
                    except ssl.SSLWantReadError:
                        pass
                    radio.incoming.write(outgoing.read())
                    if radio.tls.version() and server.version():
                        break
            except ssl.SSLError:
                self.assertNotEqual(secret, key)
                continue
            self.assertEqual(secret, key)
            incoming.write(radio.encode(b"PING\n"))
            self.assertEqual(server.read(), b"PING\n")
            server.write(b"PONG\n")
            self.assertEqual(list(radio.decode(outgoing.read())), [b"PONG\n"])

    @unittest.skipUnless(
        os.name == "posix" and shutil.which("cc") and getattr(ssl, "HAS_PSK", False),
        "Needs a Unix C compiler and Python with OpenSSL PSK",
    )
    async def test_python_client_and_native_radio_worker(self):
        # RADIO_FIXTURE receives an already connected socket on fd 3. It never
        # opens Bluetooth, talks to a device or reads the real pairing file.
        env = os.environ.copy()
        if sys.platform == "darwin":
            for prefix in ("/opt/homebrew", "/usr/local"):
                library = Path(prefix) / "opt/openssl@3/lib"
                if (library / "libssl.3.dylib").is_file():
                    env["DYLD_LIBRARY_PATH"] = str(library)
                    break
            else:
                self.skipTest("Homebrew OpenSSL 3 unavailable")
        elif (
            sys.platform != "linux" or ctypes.util.find_library("ssl") != "libssl.so.3"
        ):
            self.skipTest("OpenSSL 3 unavailable")
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            worker = Path(tmp) / "worker"
            await asyncio.to_thread(
                subprocess.run,
                [
                    "cc",
                    "-std=c11",
                    "-O2",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-DRADIO_FIXTURE",
                    ROOT / "native/radio.c",
                    "-ldl",
                    "-o",
                    worker,
                ],
                check=True,
                timeout=30,
            )
            key = os.urandom(32)
            secret = Path(tmp) / "test.key"
            secret.write_bytes(key)
            secret.chmod(0o600)
            path = str(Path(tmp) / "shell.sock")
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(path)
                listener.listen(1)
                listener.setblocking(False)
                for paired in (False, True):
                    with self.subTest(paired=paired):
                        async with asyncio.timeout(8):
                            await self.exchange(
                                worker,
                                secret,
                                path,
                                env,
                                listener,
                                key if paired else os.urandom(32),
                                paired,
                            )

    async def exchange(self, worker, secret, path, env, listener, key, paired):
        server, client = socket.socketpair()
        with server:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-B",
                "-c",
                "import os,sys;os.dup2(int(sys.argv[1]),3);os.execv(sys.argv[2],sys.argv[2:])",
                str(server.fileno()),
                worker,
                secret,
                path,
                env=env,
                pass_fds=(server.fileno(),),
            )
        reader, writer = await asyncio.open_connection(sock=client)
        stream = SimpleNamespace(stdout=reader, stdin=writer)
        radio = Radio(key)
        try:
            if not paired:
                with self.assertRaises(OSError):
                    await radio.handshake(stream)
                self.assertEqual(await proc.wait(), 0)
                with self.assertRaises(BlockingIOError):
                    listener.accept()
                return
            await radio.handshake(stream)
            shell, _ = await asyncio.get_running_loop().sock_accept(listener)
            shell_reader, shell_writer = await asyncio.open_connection(sock=shell)
            try:
                self.assertEqual(await shell_reader.readline(), b"HELLO\tBT\n")
                shell_writer.write(b"READY\nOPEN\trelay\n")
                payload = b""
                while not payload.endswith(b"OPEN\trelay\n"):
                    chunk = await reader.read(500)
                    self.assertTrue(chunk)
                    payload += b"".join(radio.decode(chunk))
                self.assertEqual(payload, b"READY\nOPEN\trelay\n")
                writer.write(radio.encode(b"PING\n"))
                self.assertEqual(await shell_reader.readline(), b"PING\n")
            finally:
                shell_writer.close()
                await shell_writer.wait_closed()
        finally:
            writer.close()
            await writer.wait_closed()
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()

    async def test_wireless_preference_and_usb_reconnect(self):
        modes = []
        with patch("bridge.transport.credentials", return_value=None):
            hub = Hub(
                catalog(), "fake-adb", "sample", asyncio.Event(), modes.append, Mock()
            )
        usb, bt = Mock(kind="USB"), Mock(kind="Bluetooth")
        hub.peers.update(USB=usb, Bluetooth=bt)
        hub.ready(usb)
        hub.ready(bt)
        usb.task.cancel.assert_called_once()
        self.assertIs(hub.current, bt)
        hub.drop(usb)
        hub.drop(bt)
        self.assertEqual(hub.retry["USB"], 0)
        self.assertEqual(modes, ["USB", "Bluetooth", "offline"])

    async def test_usb_disconnection_heartbeat_and_reconnect(self):
        # A real subprocess pipe, with no ADB, host HTTP, USB or radio calls.
        seen = []
        stop = asyncio.Event()

        async def fetch(path, body=None):
            return TICKET

        def factory(data, send, kind):
            return Session(data, send, kind, fetch)

        def fake_peer(hub, kind, args):
            return Peer(
                hub,
                kind,
                [
                    sys.executable,
                    "-I",
                    "-u",
                    "-c",
                    (
                        'import sys; print("READY"); print("OPEN\\tsnake"); '
                        'next(x for x in sys.stdin if x.strip()=="PING"); print("PONG"); sys.stdin.read()'
                    ),
                ],
            )

        async def wait_until(condition):
            async with asyncio.timeout(3):
                while not condition():
                    await asyncio.sleep(0.01)

        with (
            patch("bridge.transport.credentials", return_value=None),
            patch("bridge.transport.Peer", fake_peer),
        ):
            hub = Hub(catalog(), "stub", "unit", stop, seen.append, factory)
            try:
                hub.step()
                await wait_until(lambda: hub.current is not None)
                usb = hub.current
                previous = usb.last
                usb.ping -= 5
                hub.step()
                await wait_until(lambda: usb.last > previous)
                usb.last -= 13
                hub.step()
                await wait_until(lambda: hub.current is None)
                hub.retry["USB"] = 0
                hub.step()
                await wait_until(lambda: hub.current is not None)
                self.assertIsNot(hub.current, usb)
                self.assertEqual(seen, ["USB", "offline", "USB"])
            finally:
                await hub.shutdown()

    async def test_config_reload_keeps_last_valid_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "config.json"
            initial = catalog()
            config.write_text(json.dumps(initial.cfg))
            bundle = check_bundle(include_apps=True)
            stop = asyncio.Event()
            watcher = Mock()
            steps = []

            async def shutdown():
                steps.append("stopped")

            watcher.shutdown = shutdown

            def step():
                steps.append("step")
                if len(steps) == 1:
                    config.write_text("{}")
                    os.utime(config, (10, 10))
                else:
                    config.write_text(json.dumps({**initial.cfg, "accent": "#aaaaaa"}))
                    os.utime(config, (20, 20))
                    stop.set()

            watcher.step = step
            with patch("scripts.native.Hub", return_value=watcher), patch("sys.stderr"):
                await attach(
                    "unused", "unit", initial, bundle, config, Mock(), Mock(), stop
                )
            self.assertEqual(watcher.update.call_count, 1)
            self.assertEqual(watcher.update.call_args.args[0].cfg["accent"], "#aaaaaa")
            self.assertEqual(steps, ["step", "step", "stopped"])

    async def test_fail_closed_on_unready_or_oversized_stream(self):
        with patch("bridge.transport.credentials", return_value=None):
            hub = Hub(catalog(), "unused", "sample", asyncio.Event(), Mock(), Mock())
        program = 'print("OPEN\\trelay\\nANSWER\\t1\\t1\\n" + ("a"*4097))'
        peer = Peer(hub, "USB", [sys.executable, "-I", "-c", program])
        hub.peers["USB"] = peer
        await asyncio.wait_for(peer.task, 5)
        hub.factory.assert_not_called()
        self.assertFalse(hub.peers)


if __name__ == "__main__":
    unittest.main()
