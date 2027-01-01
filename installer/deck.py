"""Optional USB browser compatibility layer. Never used by native Dash."""

import hashlib
import http.client
import http.server
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = 8177
BLOOD = 8174
TARGET = "/usr/share/qt-superbird-app/webapp/index.html"
LAUNCHER = "/tmp/blood-thing-launcher.html"
SCRIPTS = {
    "/icons.js": "web/icons.js",
    "/ui.js": "web/ui.js",
    "/views/companion.js": "apps/standby/view.js",
}
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
)
WORKER_CSP = (
    "default-src 'none'; script-src 'unsafe-eval'; connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)


def assets(full, revision):
    def read(path):
        return (ROOT / path).read_bytes()

    files = {
        "/ready.svg": (
            "image/svg+xml",
            b'<svg xmlns="http://www.w3.org/2000/svg" width="1" height="1"/>',
        ),
        "/panel.js": ("text/javascript", read("apps/inbox/panel.js")),
    }
    if not full:
        files["/"] = ("text/html; charset=utf-8", read("apps/inbox/panel.html"))
        return files
    renderer = os.getenv("BLOOD_THING_RENDERER") or "gl"
    strands = int(os.getenv("BLOOD_THING_STRANDS") or 0)
    if renderer not in ("gl", "blood", "canvas") or not 0 <= strands <= 128:
        raise ValueError("Choose gl, blood or canvas and 0 to 128 strands")
    tag = f'<meta name="deck-version" content="{revision}"'
    wasm = ROOT / "renderer/wave.wasm"
    if wasm.exists():
        data = wasm.read_bytes()
        if data.startswith(b"\x00asm\x01\x00\x00\x00"):
            tag += f' data-wave="blood" data-renderer="{renderer}" data-strands="{strands}"'
            files["/renderer/wave.wasm"] = ("application/wasm", data)
            for file in ("deck.js", "wave.js"):
                path = "renderer/" + file
                files["/" + path] = ("text/javascript", read(path))
    files["/device"] = (
        "text/html; charset=utf-8",
        read("web/index.html").replace(b"<head>", b"<head>" + tag.encode() + b">", 1),
    )
    for route, path in SCRIPTS.items():
        files[route] = ("text/javascript", read(path))
    css = re.sub(
        rb"([\d.]+)cqw",
        lambda m: f"{float(m[1]) * 8:.2f}px".encode(),
        read("web/style.css"),
    )
    files["/style.css"] = ("text/css", css + b"\n" + read("web/embedded.css"))
    return files


def upstream(path, body=None):
    """Use only the fixed Blood loopback origin. No redirects, cookies or auth."""
    conn = http.client.HTTPConnection(HOST, BLOOD, timeout=1.5)
    try:
        headers = {
            "Origin": f"http://{HOST}:{BLOOD}",
            "X-Blood-Thing": "dial",
            "Content-Type": "application/json",
        }
        conn.request("GET" if body is None else "POST", path, body, headers)
        response = conn.getresponse()
        if 300 <= response.status < 400:
            raise RuntimeError("Unexpected redirect from Blood")
        return response.status, response.read()
    finally:
        conn.close()


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 4

    def log_message(self, *args):
        pass

    def respond(self, code, data=b"", mime="text/plain"):
        self.send_response(code)
        if code == 302:
            self.send_header("Location", "/device#inbox")
        if self.server.full:
            self.send_header("X-Screen-Version", self.server.revision)
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            WORKER_CSP if self.path == "/renderer/wave.js" else CSP,
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def allowed(self):
        port = self.server.server_port
        return len(self.headers.get_all("Host", [])) == 1 and self.headers["Host"] in (
            f"{HOST}:{port}",
            f"localhost:{port}",
        )

    def do_GET(self):
        if not self.allowed():
            return self.respond(403)
        if self.server.full and self.path == "/":
            return self.respond(302)
        if self.path in self.server.assets:
            mime, data = self.server.assets[self.path]
            return self.respond(200, data, mime)
        if self.server.full and self.path == "/boot":
            return self.forward()
        self.respond(404)

    def do_POST(self):
        if self.path != "/inbox" and not (self.server.full and self.path == "/input"):
            return self.respond(404)
        if (
            not self.allowed()
            or self.headers.get_all("Origin") != ["http://" + self.headers["Host"]]
            or self.headers.get_all("X-Blood-Thing") != ["dial"]
            or self.headers.get_all("Content-Type") != ["application/json"]
        ):
            return self.respond(403)
        sizes = self.headers.get_all("Content-Length", [])
        if (
            "Transfer-Encoding" in self.headers
            or len(sizes) != 1
            or not re.fullmatch(r"[0-9]{1,10}", sizes[0])
        ):
            return self.respond(400)
        size = int(sizes[0])
        if size > 512:
            return self.respond(413)
        body = self.rfile.read(size)
        if len(body) != size:
            return self.respond(400)
        try:
            data = json.loads(body.decode())
        except ValueError:
            return self.respond(400)
        if self.path == "/inbox":
            actions = (
                ("read", "answer", "count") if self.server.full else ("read", "answer")
            )
            if not isinstance(data, dict) or data.get("action") not in actions:
                return self.respond(400)
        self.forward(body)

    def forward(self, body=None):
        try:
            status, data = upstream(self.path, body)
        except (OSError, RuntimeError, http.client.HTTPException):
            return self.respond(502)
        if self.path == "/inbox" and status == 200:
            self.server.polling.set()
        self.respond(status, data, "application/json")


class Server(http.server.ThreadingHTTPServer):
    def __init__(self, full, port=PORT):
        self.full = full
        self.polling = threading.Event()
        self.revision = str(time.time_ns())
        self.assets = assets(full, self.revision)
        self.stamp = self.changes() if full else None
        super().__init__((HOST, port), Handler)

    @staticmethod
    def changes():
        paths = [
            *SCRIPTS.values(),
            "web/index.html",
            "web/style.css",
            "web/embedded.css",
            "renderer/deck.js",
            "renderer/wave.js",
            "renderer/wave.wasm",
        ]
        result = []
        for name in paths:
            try:
                result.append((ROOT / name).stat().st_mtime_ns)
            except FileNotFoundError:
                result.append(None)
        return result

    def reload(self):
        try:
            stamp = self.changes()
            if stamp != self.stamp:
                revision = str(time.time_ns())
                files = assets(True, revision)
                self.assets, self.revision, self.stamp = files, revision, stamp
                print("Browser display updated")
        except (OSError, ValueError):
            print("Keeping the previous browser display")


def host_ready():
    try:
        code, body = upstream("/boot")
    except ConnectionRefusedError:
        return False
    data = json.loads(body)
    if (
        code != 200
        or not isinstance(data, dict)
        or not data.get("native")
        or data.get("preview")
        or not any(
            isinstance(app, dict) and app.get("id") == "inbox"
            for app in (data.get("apps") or [])
        )
    ):
        raise RuntimeError("Port 8174 needs a loopback Blood host with Inbox enabled.")
    return True


@contextmanager
def blood_host():
    if host_ready():
        yield None
        return
    compiler = os.environ.get("BLOOD_BIN") or Path.home() / ".blood/bin/blood"
    subprocess.run(
        [compiler if Path(compiler).is_file() else "blood", "build"],
        cwd=ROOT,
        check=True,
    )
    child = subprocess.Popen(
        [ROOT / "blood_thing"],
        cwd=ROOT,
        env={**os.environ, "DASH_PYTHON": sys.executable},
    )
    try:
        for _ in range(50):
            if child.poll() is not None:
                break
            if host_ready():
                yield child
                return
            time.sleep(0.1)
        raise RuntimeError("Could not start the local Blood host.")
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


def check_browser(device):
    mode = device(
        "shell",
        "if test -f /etc/supervisor.d/blood-thing-native.conf "
        "|| pidof blood-thing >/dev/null; then echo native; else echo browser; fi",
    )
    if mode != "browser":
        raise RuntimeError("Native desktop owns this display. Use ./install start.")


def mount(device):
    launcher = ROOT / "web/usb-start.html"
    expected = hashlib.sha256(launcher.read_bytes()).hexdigest() + " "
    mounts = device("shell", "cat /proc/mounts").splitlines()
    if not any(line.split()[1:2] == [TARGET] for line in mounts):
        device("push", launcher, LAUNCHER)
        if not device("shell", "sha256sum " + LAUNCHER).startswith(expected):
            raise RuntimeError("The uploaded launcher did not match the local file.")
        device("shell", f"chmod 644 {LAUNCHER} && mount -o bind {LAUNCHER} {TARGET}")
    if not device("shell", "sha256sum " + TARGET).startswith(expected):
        raise RuntimeError(
            "Unexpected browser mount. Reconnect to clear temporary mounts."
        )
    if "started" not in device("shell", "supervisorctl restart chromium"):
        raise RuntimeError("Browser did not restart")


def discover(adb):
    if sys.platform == "darwin":
        tree = subprocess.check_output(
            ["/usr/sbin/ioreg", "-p", "IOUSB", "-l", "-w", "0"], text=True, timeout=10
        )
        products = re.findall(r'"USB Product Name" = "([^"]+)"', tree)
        print("Mac USB products ·", ", ".join(products) or "none named")
        for item in tree.split("+-o "):
            if '"idVendor" = 7054' in item and '"idProduct" = 49155' in item:
                print(
                    "Amlogic USB boot device detected. ADB is unavailable in boot mode."
                )
                break
    subprocess.run([adb, "devices", "-l"], check=True, timeout=15)


def start(adb, serial, find, mode="deck"):
    if mode != "panel" and not adb:
        raise RuntimeError("Install Android Platform Tools first.")
    if mode == "deck" and not serial:
        mode = "ready"
    full = mode == "deck"
    tunnel = mode in ("deck", "usb")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    def device(*args):
        return subprocess.check_output(
            [adb, "-s", serial, *args], timeout=18, text=True, stderr=subprocess.PIPE
        ).strip()

    if tunnel:
        if not serial or find(adb) != serial:
            raise RuntimeError("Connect the paired Car Thing first.")
        if full:
            check_browser(device)
        else:
            print(
                device(
                    "shell",
                    "uname -m; cat /sys/class/graphics/fb0/virtual_size 2>/dev/null; "
                    "grep -E 'N: Name|H: Handlers' /proc/bus/input/devices 2>/dev/null; "
                    "command -v chromium || command -v qt-superbird-app || true",
                )
            )
    with blood_host() as child:
        if mode == "ready":
            print("Live inbox · http://127.0.0.1:8174/device#inbox")
            discover(adb)
            if child:
                print("Keep this terminal open to run the host. Press Ctrl+C to stop.")
                while child.poll() is None and not stop.wait(1):
                    pass
            return
        with Server(full) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            forward = False
            port = f"tcp:{PORT}"
            try:
                if tunnel:
                    resume = (
                        full
                        and os.getenv("BLOOD_THING_RESUME") == "1"
                        and server.polling.wait(2.5)
                    )
                    if not resume:
                        device("reverse", "--no-rebind", port, port)
                    forward = True
                    if full and not resume:
                        mount(device)
                print(f"Browser bridge · http://{HOST}:{PORT}/ · Ctrl+C to stop")
                while not stop.wait(3):
                    if child and child.poll() is not None:
                        raise RuntimeError("The Blood host exited.")
                    if not full:
                        continue
                    server.reload()
                    try:
                        # Wait for USB re-enumeration, then revalidate firmware and desktop
                        # ownership before creating a fresh RAM-only mount.
                        if forward:
                            if device("get-state") == "device":
                                continue
                            forward = False
                        if find(adb) != serial:
                            continue
                        check_browser(device)
                        device("reverse", "--no-rebind", port, port)
                        forward = True
                        mount(device)
                    except subprocess.CalledProcessError as err:
                        if "not found" in (err.stderr or ""):
                            forward = False
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if forward:
                    try:
                        device("reverse", "--remove", port)
                    except (OSError, subprocess.SubprocessError):
                        pass
                server.shutdown()
                thread.join()
