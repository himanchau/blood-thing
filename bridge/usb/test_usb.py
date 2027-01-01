"""Offline Dash USB protocol. No IOKit device discovery, claims or real sessions."""

import socket
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

USB = Path(__file__).resolve().parent
ROOT = USB.parents[1]
VERSION = 0x01000000
BANNER = b"device::ro.product.name=spotify-car-thing;ro.product.model=Car Thing;ro.product.device=superbird;\0"
COMMAND = ("cd /var/blood-thing/current && test -S /tmp/blood-thing.sock && stty raw -echo && "
           "export LD_LIBRARY_PATH=. && exec ./blood-thing --attach")
VIEW = "stty raw -echo && cd /var/blood-thing/current && LD_LIBRARY_PATH=. exec ./blood-thing --view"

# This harness links only the protocol and the compiled verification script.
# A socket pair stands in for the two USB endpoints.
HARNESS = """
#include "channel.h"
#include <signal.h>
#include <stdlib.h>
#include <sys/socket.h>
#include <unistd.h>
static bool input(void *ctx, void *data, uint32_t count) {
    return recv(*(int *)ctx, data, count, MSG_WAITALL) == (ssize_t)count;
}
static bool output(void *ctx, const void *data, uint32_t count) {
    return send(*(int *)ctx, data, count, 0) == (ssize_t)count;
}
static void cancel(void *ctx) {
    shutdown(*(int *)ctx, SHUT_RD);
}
int main(int argc, const char **argv) {
    signal(SIGPIPE, SIG_IGN);
    if (argc != 4 || !valid_serial(argv[1]) || operation(argv[2]) == DENY) return 2;
    int fd = atoi(argv[3]);
    Bulk bulk = {&fd, input, output, cancel};
    return tunnel(bulk, operation(argv[2]), 0, 1);
}
"""


class USBProtocol(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        work = Path(temporary.name)
        cls.command = subprocess.check_output(["sh", ROOT / "macos/make-probe.sh"])
        (work / "probe.h").write_text("".join(f"{x}," for x in cls.command))
        (work / "harness.c").write_text(HARNESS)
        cls.client = work / "client"
        subprocess.run(["cc", "-Wall", "-Wextra", "-Werror", "-O2", "-pthread", "-I", USB,
                        "-I", work, USB / "channel.c", work / "harness.c", "-o", cls.client], check=True)

    def start(self, command, serial="dash-123"):
        self.peer, pipe = socket.socketpair()
        self.peer.settimeout(2)
        self.addCleanup(self.peer.close)
        with pipe:
            child = subprocess.Popen([self.client, serial, command, str(pipe.fileno())],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     pass_fds=[pipe.fileno()])
        self.addCleanup(self.cleanup, child)
        return child

    def cleanup(self, child):
        if child.poll() is None:
            child.kill()
        child.communicate(timeout=2)

    def exact(self, size):
        buf = b""
        while len(buf) < size:
            more = self.peer.recv(size - len(buf))
            self.assertTrue(more)
            buf += more
        return buf

    def receive(self, want, a, b, data=b""):
        header = self.exact(24)
        cmd, left, right, size, checksum, magic = struct.unpack("<4sIIII4s", header)
        self.assertEqual((cmd, left, right, size), (want, a, b, len(data)))
        self.assertEqual(magic, bytes(x ^ 255 for x in want))
        self.assertEqual(checksum, sum(data))
        self.assertEqual(self.exact(size), data)

    def send(self, command, a, b, data=b"", *, bad_sum=False, bad_size=False, bad_magic=False):
        magic = bytes(x ^ 255 for x in command)
        packet = struct.pack("<4sIIII4s", command, a, b, 4097 if bad_size else len(data),
                             sum(data) + int(bad_sum), b"xxxx" if bad_magic else magic)
        self.peer.sendall(packet + data)

    def connect(self, command):
        child = self.start(command)
        self.receive(b"CNXN", VERSION, 4096, b"host::\0")
        self.send(b"CNXN", VERSION, 4096, BANNER)
        self.receive(b"OPEN", 1, 0, b"shell:" + command.encode() + b"\0")
        self.send(b"OKAY", 29, 1)
        return child

    def test_read_only_verification(self):
        child = self.connect(self.command.decode())
        self.send(b"WRTE", 29, 1, b"STATUS 1 1 0 hash -\r\nREADY\r\n")
        self.receive(b"OKAY", 1, 29)
        self.send(b"CLSE", 29, 1)
        self.receive(b"CLSE", 1, 29)
        self.assertEqual(child.wait(timeout=2), 0)
        self.assertEqual(child.stdout.read(), b"STATUS 1 1 0 hash -\nREADY\n")

    def test_full_duplex_attach(self):
        for command in [COMMAND, COMMAND + " --force-usb"]:
            with self.subTest(command=command):
                child = self.connect(command)
                self.send(b"WRTE", 29, 1, b"READY\nOPEN\trelay\n")
                self.receive(b"OKAY", 1, 29)
                child.stdin.write(b"x" * 4096 + b"PING\n")
                child.stdin.flush()
                self.receive(b"WRTE", 1, 29, b"x" * 4096)
                # Remote data may be ready before our first ACK.
                self.send(b"WRTE", 29, 1, b"CAP\tMEDIA1\n")
                self.receive(b"OKAY", 1, 29)
                self.send(b"OKAY", 29, 1)
                self.receive(b"WRTE", 1, 29, b"PING\n")
                self.send(b"OKAY", 29, 1)
                self.send(b"WRTE", 29, 1, b"PONG\n")
                self.receive(b"OKAY", 1, 29)
                child.stdin.close()
                self.receive(b"CLSE", 1, 29)
                self.assertEqual(child.wait(timeout=2), 0)
                self.assertEqual(child.stdout.read(), b"READY\nOPEN\trelay\nCAP\tMEDIA1\nPONG\n")

    def test_viewer_keeps_binary_bytes(self):
        child = self.connect(VIEW)
        pixels = bytes(range(256)) * 16
        self.send(b"WRTE", 29, 1, pixels)
        self.receive(b"OKAY", 1, 29)
        self.send(b"CLSE", 29, 1)
        self.receive(b"CLSE", 1, 29)
        self.assertEqual(child.wait(timeout=2), 0)
        self.assertEqual(child.stdout.read(), pixels)

    def test_reject_unapproved_operations_before_handshake(self):
        for command, serial in [(COMMAND + "; echo no", "one"), ("", "one"), ("id", "one"),
                                 (self.command.decode() + "\n", "one"), (VIEW, "-x"), (VIEW, "foo\n")]:
            child = self.start(command, serial)
            self.assertEqual(child.wait(timeout=2), 2)
            self.assertEqual(self.peer.recv(24), b"")

    def test_auth_and_invalid_frames_end_connection(self):
        for cmd, body, flags in [
            (b"AUTH", b"challenge", {}), (b"STLS", b"", {}),
            (b"CNXN", b"bootloader::", {}), (b"CNXN", b"device::ro.product.device=other;", {}),
            (b"CNXN", BANNER, {"bad_sum": True}), (b"CNXN", BANNER, {"bad_magic": True}),
            (b"CNXN", b"", {"bad_size": True}),
        ]:
            child = self.start(COMMAND)
            self.receive(b"CNXN", VERSION, 4096, b"host::\0")
            self.send(cmd, VERSION, 4096, body, **flags)
            self.assertEqual(child.wait(timeout=2), 1)
            self.assertEqual(self.peer.recv(24), b"")

    def test_reject_other_channel_and_disconnect(self):
        child = self.connect(COMMAND)
        self.send(b"WRTE", 30, 1, b"READY\n")
        self.receive(b"CLSE", 1, 29)
        self.assertEqual(child.wait(timeout=2), 1)
        self.assertEqual(child.stdout.read(), b"")
        child = self.connect(COMMAND)
        self.peer.close()
        self.assertEqual(child.wait(timeout=2), 1)


if __name__ == "__main__":
    unittest.main()
