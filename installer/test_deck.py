"""Loopback tests with a fake host and fake ADB, no physical device."""

import hashlib
import http.client
import threading
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

if __package__:
    from . import deck
else:
    import deck


@contextmanager
def bridge(full=True):
    with deck.Server(full, 0) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.02,))
        thread.start()

        def call(path, body=None, **headers):
            conn = http.client.HTTPConnection(*server.server_address, timeout=2)
            try:
                conn.request(
                    "POST" if body is not None else "GET",
                    path,
                    body,
                    {
                        "Origin": f"http://127.0.0.1:{server.server_port}",
                        "X-Blood-Thing": "dial",
                        "Content-Type": "application/json",
                        **headers,
                    },
                )
                response = conn.getresponse()
                return response.status, response.headers, response.read()
            finally:
                conn.close()

        try:
            yield call
        finally:
            server.shutdown()
            thread.join()


class DeckTests(unittest.TestCase):
    def test_assets_and_allowlist(self):
        with bridge() as call:
            self.assertEqual(call("/")[1]["Location"], "/device#inbox")
            status, headers, data = call("/device")
            self.assertEqual(status, 200)
            self.assertIn(
                b'deck-version" content="' + headers["X-Screen-Version"].encode(), data
            )
            self.assertNotIn(b"cqw", call("/style.css")[2])
            self.assertIn(
                "unsafe-eval", call("/renderer/wave.js")[1]["Content-Security-Policy"]
            )
            self.assertNotIn("unsafe-eval", headers["Content-Security-Policy"])
            self.assertEqual(call("/boot", Host="elsewhere")[0], 403)
            for path in (
                "/.local/paired-device",
                "/../package.json",
                "/agent",
                "/boot?x=1",
            ):
                self.assertEqual(call(path)[0], 404)

    def test_input_inbox_and_origin(self):
        with (
            bridge() as call,
            patch.object(deck, "upstream", return_value=(200, b"{}")) as host,
        ):
            self.assertEqual(call("/agent", "{}")[0], 404)
            self.assertEqual(call("/inbox", '{"action":"submit"}')[0], 400)
            self.assertEqual(call("/input", " " * 513)[0], 413)
            self.assertEqual(call("/input", "{")[0], 400)
            self.assertEqual(call("/input", "{}", Origin="http://foreign")[0], 403)
            self.assertEqual(
                call("/input", "{}", **{"X-Blood-Thing": "display"})[0], 403
            )
            self.assertEqual(
                call("/input", "{}", **{"Content-Type": "text/plain"})[0], 403
            )
            host.assert_not_called()
            for path, body in [
                ("/input", b"{}"),
                ("/inbox", b'{"action":"answer"}'),
                ("/boot", None),
            ]:
                self.assertEqual(call(path, body)[0], 200)
                host.assert_called_with(path, body)

    def test_panel_does_not_forward_live_inputs(self):
        with bridge(False) as call, patch.object(deck, "upstream") as host:
            self.assertEqual(call("/")[0], 200)
            self.assertEqual(call("/input", "{}")[0], 404)
            self.assertEqual(call("/inbox", '{"action":"count"}')[0], 400)
            self.assertEqual(call("/boot")[0], 404)
            host.assert_not_called()

    def test_browser_cannot_overlay_native(self):
        for reply in ("native", "", "unknown"):
            device = Mock(return_value=reply)
            with self.assertRaises(RuntimeError):
                deck.check_browser(device)
            device.assert_called_once()

    def test_ram_mount_checks_both_hashes_and_refuses_other_mounts(self):
        digest = (
            hashlib.sha256((deck.ROOT / "web/usb-start.html").read_bytes()).hexdigest()
            + "  launcher"
        )
        device = Mock(side_effect=["", "", digest, "", digest, "started"])
        deck.mount(device)
        self.assertEqual(
            device.call_args.args, ("shell", "supervisorctl restart chromium")
        )
        for replies in (
            ["", "", "wrong"],
            ["", "", digest, "", "wrong"],
            [f"source {deck.TARGET} ext4 ro 0 0", "wrong"],
        ):
            device = Mock(side_effect=replies)
            with self.assertRaises(RuntimeError):
                deck.mount(device)
            self.assertNotIn("restart", str(device.call_args_list))

    def test_browser_never_claims_unpaired_device(self):
        with (
            patch.object(deck.signal, "signal"),
            patch.object(deck, "blood_host") as host,
        ):
            with self.assertRaises(RuntimeError):
                deck.start("adb", "one", lambda _: "other")
            host.assert_not_called()
