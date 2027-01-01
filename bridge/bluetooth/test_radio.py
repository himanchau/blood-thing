"""Offline Mac TLS interoperability. The production RFCOMM executable is never launched."""

import hashlib
import json
import os
import select
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class Radio(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(dir="/tmp")
        cls.addClassCleanup(temporary.cleanup)
        cls.bin = Path(temporary.name)
        subprocess.run(
            ["sh", ROOT / "bridge/bluetooth/build.sh", cls.bin, cls.bin / "notices"],
            check=True,
        )
        # Substitute a fixture for the byte pipe before any launch. It uses
        # the encrypted socket on fd 3 just as the device radio fixture does.
        helper = cls.bin / "dash-rfcomm"
        helper.unlink()
        subprocess.run(
            ["clang", "-O2", "-Wall", "-Werror", "-DRADIO_FIXTURE", "-Dmain=radio_fixture",
             "-c", ROOT / "native/radio.c", "-o", cls.bin / "fixture.o"],
            check=True,
        )
        wrapper = cls.bin / "wrapper.c"
        wrapper.write_text("""
#include <unistd.h>
#include <stdlib.h>
#include <string.h>
int radio_fixture(int, char **);
int main(void) {
    const char *address = getenv("BLOOD_THING_RADIO_ADDRESS");
    if (!address || strcmp(address, "12:34:56:78:AB:CD")) return 4;
    if (getenv("DASH_SERIAL") || getenv("DASH_HOME")) return 5;
    if (dup2(0, 3) < 0) return 6;
    char *argv[] = {"fixture", "device.key", "panel.sock", NULL};
    return radio_fixture(3, argv);
}
""")
        subprocess.run(["clang", wrapper, cls.bin / "fixture.o", "-o", helper], check=True)
        cls.client = cls.bin / "dash-radio"
        for lib in ("libssl", "libcrypto", "/opt/homebrew", "/usr/local"):
            assert lib not in subprocess.check_output(["otool", "-L", cls.client], text=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.env = {"DASH_HOME": str(self.work), "DASH_SERIAL": "sample"}
        self.server = socket.socket(socket.AF_UNIX)
        self.addCleanup(self.server.close)
        self.server.settimeout(3)
        self.server.bind(str(self.work / "panel.sock"))
        self.server.listen(1)
        self.device = self.work / "device.key"
        self.device.write_bytes(os.urandom(32))
        self.device.chmod(0o600)
        self.config = self.work / "radio.json"
        self.write()

    def write(self, **overrides):
        fields = {
            "unit": hashlib.sha256(self.env["DASH_SERIAL"].encode()).hexdigest(),
            "address": "12:34:56:78:ab:cd",
            "key": self.device.read_bytes().hex(),
        }
        self.config.write_text(json.dumps({**fields, **overrides}))
        self.config.chmod(0o600)

    def start(self):
        child = subprocess.Popen(
            [self.client], env=self.env, cwd=self.work, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0,
        )
        self.addCleanup(self.close_child, child)
        return child

    def close_child(self, child):
        if child.poll() is None:
            child.terminate()
        try:
            _, err = child.communicate(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise
        self.assertEqual(err, b"")

    def reject(self, expected):
        child = self.start()
        self.assertEqual(child.wait(timeout=3), expected)
        self.assertEqual(child.stdout.read(), b"")
        self.assertFalse(select.select([self.server], [], [], 0)[0])

    def test_refuse_untrusted_pairings(self):
        self.config.chmod(0o644)
        self.reject(2)
        self.write(unit="0" * 64)
        self.reject(2)
        self.write(key="aa")
        self.reject(2)
        self.write(address="00:00:00:00:00:00")
        self.reject(2)
        self.write()
        copy = self.work / "other"
        self.config.rename(copy)
        self.config.symlink_to(copy)
        self.reject(2)
        self.config.unlink()
        self.reject(2)

    def test_wrong_device_key(self):
        self.write(key=os.urandom(32).hex())
        self.reject(1)

    def test_tunnel_and_preemption(self):
        child = self.start()
        panel, _ = self.server.accept()
        with panel, panel.makefile("rb") as source:
            panel.settimeout(2)
            self.assertEqual(source.readline(), b"HELLO\tBT\n")
            panel.sendall(b"READY\nOPEN\trelay\n")
            self.assertTrue(select.select([child.stdout], [], [], 2)[0])
            self.assertEqual(child.stdout.readline(), b"READY\n")
            self.assertEqual(child.stdout.readline(), b"OPEN\trelay\n")
            payload = b"PING\n" + b"A" * 49152 + b"\n"
            child.stdin.write(payload)
            self.assertEqual(source.read(len(payload)), payload)
            panel.sendall(b"PONG\nCLOSED\n")
        self.assertEqual(child.wait(timeout=3), 0)
        self.assertEqual(child.stdout.read(), b"PONG\nCLOSED\n")


if __name__ == "__main__":
    unittest.main()
