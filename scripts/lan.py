"""Optional LAN relay for the Blood simulator. Never proxy the live host."""

import argparse
import http.client
import ipaddress
import json
import signal
import socket
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PREVIEW_PORT = 8176
ORIGIN = f"http://127.0.0.1:{PREVIEW_PORT}"
ASSETS = {
    "/",
    "/device",
    "/boot",
    "/style.css",
    "/ui.js",
    "/icons.js",
    "/renderer/wave.wasm",
    "/views/companion.js",
}


def address(value):
    ip = ipaddress.IPv4Address(value)
    if not any(
        ip in ipaddress.ip_network(r)
        for r in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ):
        raise ValueError("Use a private IPv4 interface")
    return str(ip)


class Preview(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def log_message(self, *args):
        pass

    def forward(self):
        if self.server.process.poll() is not None:
            return self.send_error(503)
        host = "{}:{}".format(*self.server.server_address)
        if self.headers.get_all("Host") != [host] or self.headers.get(
            "Transfer-Encoding"
        ):
            return self.send_error(403)
        if self.command == "POST":
            if self.path not in {"/input", "/inbox"} or self.headers.get_all(
                "Origin"
            ) != ["http://" + host]:
                return self.send_error(403)
        elif self.path not in ASSETS:
            return self.send_error(404)
        lengths = self.headers.get_all("Content-Length", ["0"])
        if (
            len(lengths) != 1
            or not lengths[0].isascii()
            or not lengths[0].isdigit()
            or len(lengths[0]) > 4
        ):
            return self.send_error(400)
        n = int(lengths[0])
        if n > 2048 or (self.command == "GET" and n):
            return self.send_error(413)
        conn = http.client.HTTPConnection("127.0.0.1", PREVIEW_PORT, timeout=4)
        try:
            headers = {
                "Origin": ORIGIN,
                "Content-Type": self.headers.get("Content-Type", ""),
                "X-Blood-Thing": self.headers.get("X-Blood-Thing", ""),
            }
            conn.request(self.command, self.path, self.rfile.read(n), headers)
            reply = conn.getresponse()
            data = reply.read()
            self.send_response(reply.status)
            self.send_header(
                "Content-Type",
                reply.getheader("Content-Type", "application/octet-stream"),
            )
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        except (OSError, http.client.HTTPException):
            self.send_error(502)
        finally:
            conn.close()

    do_GET = forward
    do_POST = forward


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "ip", type=address, help="Private IPv4 address assigned to this computer"
    )
    target = parser.parse_args().ip
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", PREVIEW_PORT))
    child = subprocess.Popen(
        [str(ROOT / "blood_thing"), "127.0.0.1", str(PREVIEW_PORT)], cwd=ROOT, env={}
    )
    try:
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        for _ in range(50):
            if child.poll() is not None:
                raise SystemExit("Preview stopped")
            conn = http.client.HTTPConnection("127.0.0.1", PREVIEW_PORT, timeout=1)
            try:
                conn.request("GET", "/boot")
                if json.load(conn.getresponse()).get("preview") is True:
                    break
            except (OSError, http.client.HTTPException, ValueError):
                pass
            finally:
                conn.close()
            time.sleep(0.1)
        else:
            raise SystemExit("Preview did not start")
        with ThreadingHTTPServer((target, 8175), Preview) as server:
            server.process = child
            server.timeout = 0.25
            print(f"Dash · http://{target}:8175", flush=True)
            while child.poll() is None:
                server.handle_request()
    except KeyboardInterrupt:
        pass
    finally:
        child.terminate()
        try:
            child.wait(3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


if __name__ == "__main__":
    main()
