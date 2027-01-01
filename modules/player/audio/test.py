"""Offline transport checks using anonymous pipes. No adb, browser or audio device."""

import struct
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


def packet(i, pcm=bytes(1920)):
    return b"PCM1" + struct.pack("<I", i) + pcm


def probe(raw):
    return subprocess.run(
        [HERE / "play", "--probe"], input=raw, capture_output=True, timeout=4, check=False
    )


class Checks(unittest.TestCase):
    def test_stream(self):
        raw = b"DASHAUD1" + b"".join(
            packet(i) if i < 50 else packet(i, b"\xff\xff\x01\0" * 480) for i in range(100)
        )
        result = probe(raw)
        self.assertEqual(result.returncode, 0)
        self.assertIn(b"100 blocks, 50 nonzero", result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_reject(self):
        for data in (
            b"",
            b"notaudio",
            b"DASHAUD1",
            b"DASHAUD1" + packet(0)[:-1],
            b"DASHAUD1" + packet(0) + packet(2),
            b"DASHAUD1" + packet(0) + packet(0),
        ):
            self.assertNotEqual(probe(data).returncode, 0)

    def test_config(self):
        lines = (HERE / "dash.pa").read_text().splitlines()
        modules = [line.split()[1] for line in lines if line.startswith("load-module ")]
        self.assertEqual(modules, ["module-pipe-sink", "module-native-protocol-unix"])
        clients = (HERE / "99-dash.conf").read_text()
        self.assertIn("default-server = unix:/home/dash/run/pulse/native", clients)
        self.assertIn("autospawn = no", clients)
        self.assertIn("enable-shm = no", clients)
        self.assertIn("format=s16le rate=48000 channels=2", lines[1])


if __name__ == "__main__":
    unittest.main()
