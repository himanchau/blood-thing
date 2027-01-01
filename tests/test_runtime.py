"""Offline checks for the installed runtime. No real device, sessions, or LAN listener."""

import http.client
import http.server
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import lan


class RuntimeTests(unittest.TestCase):
    def test_launchers_and_catalog_without_node(self):
        # Build a disposable checkout without Node, npm, JS adapters or real pairing.
        with tempfile.TemporaryDirectory() as temp:
            tree = Path(temp)
            for name in (ROOT / "installer/release-files.txt").read_text().splitlines():
                if name.endswith((".mjs", ".js")) or name in (
                    "package.json",
                    "Install.cmd",
                ):
                    continue
                if not name.startswith(
                    ("installer/", "bridge/", "scripts/", "apps/")
                ) and name not in ("install", "blood-thing.json"):
                    continue
                (tree / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, tree / name)
            env = {"HOME": temp, "PATH": temp}
            for args in (
                ["installer/setup.py", "--help"],
                ["scripts/native.py", "--help"],
                ["scripts/lan.py", "--help"],
                ["apps/agents/relay.py", "agents"],
            ):
                result = subprocess.run(
                    [sys.executable, "-I", "-B", *args],
                    cwd=tree,
                    capture_output=True,
                    check=False,
                    env=env,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
            # Import from the temporary tree in an isolated interpreter.
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    (
                        'import sys;sys.path.insert(0,".");from scripts.native import *;'
                        'b=check_bundle(include_apps=True);c=read_catalog(ROOT/"blood-thing.json",b);'
                        'assert len(c.ids)==9 and c.data.encode()==b["catalog.tsv"]'
                    ),
                ],
                cwd=tree,
                env=env,
                capture_output=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_forwarder_filters_routes_and_credentials(self):
        for addr in ("0.0.0.0", "127.0.0.1", "::1", "8.8.8.8", "169.254.1.2"):
            with self.assertRaises(ValueError):
                lan.address(addr)
        with lan.ThreadingHTTPServer(("127.0.0.1", 0), lan.Preview) as server:
            process = server.process = Mock()
            process.poll.return_value = None
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            host = "{}:{}".format(*server.server_address)
            client = http.client.HTTPConnection

            def send(method, path, headers=None):
                c = client(*server.server_address, timeout=2)
                try:
                    c.request(method, path, headers=headers or {})
                    r = c.getresponse()
                    r.read()
                    return r.status
                finally:
                    c.close()

            try:
                with patch.object(lan.http.client, "HTTPConnection") as connect:
                    reply = connect.return_value.getresponse.return_value
                    (
                        reply.status,
                        reply.read.return_value,
                        reply.getheader.return_value,
                    ) = 200, b"{}", "application/json"
                    self.assertEqual(send("GET", "/agent"), 404)
                    self.assertEqual(send("GET", "/boot", {"Host": "other"}), 403)
                    self.assertEqual(send("POST", "/input"), 403)
                    self.assertEqual(
                        send("POST", "/agent", {"Origin": "http://" + host}), 403
                    )
                    connect.assert_not_called()
                    self.assertEqual(
                        send(
                            "GET",
                            "/boot",
                            {"Cookie": "private", "Authorization": "private"},
                        ),
                        200,
                    )
                    headers = connect.return_value.request.call_args.args[3]
                    self.assertNotIn("Cookie", headers)
                    self.assertNotIn("Authorization", headers)
                    self.assertEqual(headers["Origin"], lan.ORIGIN)
                    process.poll.return_value = 1
                    self.assertEqual(send("GET", "/"), 503)
            finally:
                server.shutdown()
                worker.join(2)


if __name__ == "__main__":
    unittest.main()
