"""Contract tests. No actual ADB, app, browser, account or provider required."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import play
import sources

VIDEO = "Test_clip-1"
MANIFEST = "https://video.twimg.com/amplify_video/123/pl/test.m3u8?tag=9"
POST = "https://x.com/example/status/123"


class Sources(unittest.TestCase):
    def test_youtube(self):
        for value in (
            VIDEO,
            "https://youtu.be/" + VIDEO,
            "https://www.youtube.com/watch?v=" + VIDEO + "&discard=private",
        ):
            result = sources.page("youtube", value, 12)
            self.assertIn("/embed/" + VIDEO + "?", result)
            self.assertIn("start=12", result)
            self.assertNotIn("private", result)
            self.assertNotIn("VIDEO_ID", result)
        for value in (
            "<script>x</script>",
            "https://bad.example/watch?v=" + VIDEO,
            "https://youtube.com/watch?v=" + VIDEO + "&v=" + VIDEO,
        ):
            with self.assertRaises(ValueError):
                sources.page("youtube", value)
        for start in (-1, 604801, True):
            with self.assertRaises(ValueError):
                sources.page("youtube", VIDEO, start)

    def test_only_public_media(self):
        self.assertIn(MANIFEST, sources.page("x", MANIFEST))
        for value in [
            MANIFEST + "&auth=secret",
            MANIFEST.replace("/pl/", "/../"),
            MANIFEST.replace("video.tw", "evil.video.tw"),
            "http://localhost/",
            POST,
        ]:
            with self.assertRaises(ValueError):
                sources.x_playlist(value)
        with patch("http.client.HTTPSConnection") as client:
            self.assertEqual(sources.x_playlist(MANIFEST), MANIFEST)
            with self.assertRaises(ValueError):
                sources.x_playlist(POST)
            client.assert_not_called()

    def test_lookup_opt_in_and_match(self):
        fixture = {
            "tweet": {
                "id": "123",
                "author": {"screen_name": "example"},
                "media": {
                    "all": [{"formats": [{"url": MANIFEST, "container": "m3u8"}]}]
                },
            }
        }
        with patch("http.client.HTTPSConnection") as client:
            conn = client.return_value
            conn.getresponse.return_value.status = 200
            conn.getresponse.return_value.read.return_value = json.dumps(
                fixture
            ).encode()
            self.assertEqual(
                sources.x_playlist(POST + "?ignored=tracking", True), MANIFEST
            )
            self.assertEqual(
                conn.request.call_args.args, ("GET", "/example/status/123")
            )
            with self.assertRaises(ValueError):
                sources.x_playlist(POST + "4", True)
            with self.assertRaises(ValueError):
                sources.x_playlist(POST.replace("example", "other"), True)
            conn.getresponse.return_value.status = 302
            with self.assertRaises(ValueError):
                sources.x_playlist(POST, True)

    @patch("time.sleep")
    @patch("sources.subprocess.run")
    def test_revalidate_before_playback(self, run, _):
        def proc(msg):
            return subprocess.CompletedProcess([], 0, stdout=msg.encode())

        trigger = proc(VIDEO + "\t5\n")
        active = proc(json.dumps({"id": VIDEO, "position": 5, "playing": True}))
        paused = proc(json.dumps({"id": VIDEO, "position": 6, "playing": False}))
        env = {"DASH_HANDOFF": "source", "DASH_MEDIA_CONTROL": "media"}
        run.side_effect = [trigger, active, proc(""), paused]
        self.assertIn("start=6", sources.handoff(env))
        self.assertEqual(run.call_args_list[2].args[0], ["media", "pause"])
        run.reset_mock()
        run.side_effect = [
            trigger,
            proc(json.dumps({"id": "changed", "position": 5, "playing": True})),
        ]
        with self.assertRaises(ValueError):
            sources.handoff(env)
        self.assertEqual(run.call_count, 2)


class Device(unittest.TestCase):
    def setUp(self):
        self.device = play.Device("adb", "TEST")
        self.path = "/var/dash-player-ABC123"

    def test_explicit_usb(self):
        for serial in ("", "--all", "abc;exit", "host:5555"):
            with self.assertRaises(play.Failure):
                play.Device("adb", serial)
        with patch.object(
            self.device, "run", return_value="TEST device usb:0 product:other"
        ) as run:
            with self.assertRaises(play.Failure):
                self.device.create()
            self.assertEqual(run.call_count, 1)

    def test_no_cleanup_of_unknown_directories(self):
        for path in ("/", "/var/dash-player-..", "/var/dash-player-ABC123;id"):
            self.device.path = path
            with patch.object(self.device, "run") as run:
                with self.assertRaises(play.Failure):
                    self.device.close()
                run.assert_not_called()

    def test_fail_closed_on_legacy_shell(self):
        self.device.path = self.path
        for msg in ("", "clean", "DASH_EXIT_1"):
            with (
                patch.object(self.device, "run", return_value=msg),
                self.assertRaises(play.Failure),
            ):
                self.device.shell("false")

    def test_checksum_and_cleanup(self):
        self.device.path = self.path
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(self.device, "run") as run,
        ):
            src = Path(tmp) / "test"
            src.write_bytes(b"test")
            run.side_effect = ["", "DASH_EXIT_0", "clean\nDASH_EXIT_0"]
            self.device.upload([src])
            self.device.close()
            verify = run.call_args_list[1].args[-1]
            self.assertIn("sha256sum -c -", verify)
            self.assertIn(play.digest(src), verify)
            cleanup = run.call_args_list[2].args[-1]
            self.assertIn(self.device.tag, cleanup)
            self.assertIn("supervisorctl status blood-thing", cleanup)
            self.assertIn("rm -rf " + self.path, cleanup)

    def test_audio_only_for_youtube(self):
        self.device.path = self.path
        for service in ("youtube", "x"):
            with (
                patch.object(self.device, "spawn", return_value=Mock()) as launch,
                patch.object(self.device, "upload"),
                patch("play.ready"),
                patch.object(self.device, "shell", return_value="ok"),
            ):
                self.device.start(service, "fake page", 60)
                self.assertEqual(launch.call_count, 3 if service == "youtube" else 1)
                self.assertIn(service, launch.call_args_list[0].args[0])
                self.assertNotIn("fake page", str(launch.call_args_list))

    def test_interrupt_during_session(self):
        with (
            patch("sys.argv", ["play.py", "--usb", "youtube", VIDEO]),
            patch("play.Device") as cls,
            patch("builtins.print"),
        ):
            device = cls.return_value
            device.start.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                play.main()
            device.close.assert_called_once()

    def test_viewer_start_failure_restores_watermark(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "run").mkdir()
            water = root / "water"
            water.write_text("10\n")
            shell = (
                (play.ROOT / "receiver/session.sh")
                .read_text()
                .replace("/run/", "run/")
                .replace("/proc/sys/vm/watermark_scale_factor", "water")
            )
            (root / "session.sh").write_text(
                shell.replace('timeout -k 2 "$((seconds+3))" ', "")
            )
            (root / "cleanup.sh").write_text("touch cleanup-called\n")
            for name, script in [
                ("site", "exec sleep 4"),
                ("viewer", "cat water >during; exit 2"),
            ]:
                (root / name).write_text("#!/bin/sh\n" + script + "\n")
                (root / name).chmod(0o700)
            (root / "page.html").touch()
            result = subprocess.run(
                ["sh", "session.sh", "45", "youtube"],
                cwd=root,
                check=False,
                capture_output=True,
                timeout=8,
            )
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual((root / "during").read_text().strip(), "230")
            self.assertEqual(water.read_text().strip(), "10")
            self.assertTrue((root / "cleanup-called").exists())
            for name in ("commands", "page.html", "complete", "run/dash-player.lock"):
                self.assertFalse((root / name).exists())
