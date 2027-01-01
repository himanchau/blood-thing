"""Exercise an isolated fake USB child and fake handoff. No device, host, media or app access."""

import pathlib
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
FAKE = """#!/bin/sh
set -eu
[ "$1" = -s ] && [ "$2" = LAB ] && [ "$3" = shell ] || exit 2
case "$4" in *'--attach --force-usb') ;; *) exit 3;; esac
if [ "$MODE" = busy ]; then printf 'BUSY\n'; exit; fi
printf 'READY\nCOVER\n'
while IFS= read -r line; do
  printf '%s\n' "$line" >>wire
  case "$line" in
    'S\t1')
      printf 'CAST\tSTART\nOPEN\tspotify\nCAP\tMEDIA1\nCAP\tSTREAM2\nCAST\tSTART\n'
      if [ "$MODE" = other ]; then printf 'CLOSED\n'; exit; fi
      printf 'OPEN\tvideo\n'
      ;;
    'D\tvideo\t'*)
      case "$MODE" in
        click) printf 'CAST\tSTART\nCAST\tSTART\n';;
        cancel) printf 'CAST\tSTART\nMIRROR\tSTOP\n';;
        wrong) printf 'EVENT\tvideo\t2\t2\t0\tmedia\nCAST\tTOGGLE\nCOVER\n';;
        wait) ;;
      esac
      ;;
    PING) printf 'PONG\n';;
    Q) printf 'CLOSED\n'; exit;;
  esac
done
"""
HANDOFF = """#!/bin/sh
echo clicked >>calls
echo 'should never reach caller' >&2
if [ "$MODE" = cancel ]; then sleep 1; fi
printf '%s\n' "$FAKE_JSON"
"""
GOOD = '{"id":"A0-b_CdEF91","position":7.925,"playing":true}'


class Arm(unittest.TestCase):
    def case(self, mode, data=GOOD, arm=True, helper=None, app=False):
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            home = pathlib.Path(d)

            def executable(name, script):
                path = home / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(script)
                path.chmod(0o700)
                return str(path)

            env = {
                "ADB": executable("mock-usb", FAKE),
                "DASH_SERIAL": "LAB",
                "DASH_HANDOFF": executable("helper", HANDOFF),
                "DASH_MEDIA_CONTROL": "/usr/bin/false",
                "DASH_ARM_SECONDS": "1" if mode == "wait" else "8",
                "MODE": mode,
                "FAKE_JSON": data,
            }
            if helper:
                env["DASH_HANDOFF"] = helper
                env["DASH_MEDIA_CONTROL"] = executable("media", HANDOFF)
            if app:
                env["DASH_APP"] = str(home / "Test Dash.app")
                del env["DASH_HANDOFF"], env["DASH_MEDIA_CONTROL"]
                executable("Test Dash.app/Contents/MacOS/dash-handoff", HANDOFF)
                executable(
                    "Test Dash.app/Contents/Resources/media/bin/media-control",
                    "#!/bin/sh\nexit 1\n",
                )
            p = subprocess.run(
                [HERE / "arm", "--arm" if arm else "oops"],
                cwd=home,
                env=env,
                capture_output=True,
                timeout=10,
                check=False,
            )
            self.assertNotIn(b"should never reach caller", p.stderr)
            for name in ["calls", "wire"]:
                f = home / name
                setattr(self, name, f.read_text() if f.exists() else "")
            self.assertNotIn("A0-b_CdEF91", self.wire)
            self.assertNotIn("YOUTUBE", self.wire)
            return p.returncode, p.stdout

    def test_real_parser_fake_media(self):
        with tempfile.TemporaryDirectory(dir=HERE) as d:
            helper = pathlib.Path(d) / "dash-handoff"
            subprocess.run(
                [
                    "swiftc",
                    "-swift-version",
                    "5",
                    "-parse-as-library",
                    "-D",
                    "HANDOFF_TOOL",
                    HERE / "../../../apps/video/VideoHandoff.swift",
                    "-o",
                    helper,
                ],
                check=True,
            )
            item = '{"processIdentifier":42,"bundleIdentifier":"example.invalid","title":"Fixture","contentItemIdentifier":"https://www.youtube.com/watch?v=A0-b_CdEF91&other=redacted","playing":true,"elapsedTimeMicros":22287654}'
            self.assertEqual(
                self.case("click", data=item, helper=helper), (0, b"A0-b_CdEF91\t22\n")
            )
            self.assertEqual(self.calls, "clicked\n")
            self.assertEqual(
                self.case(
                    "click", data=item.replace("youtube.com", "example.invalid"), helper=helper
                ),
                (1, b""),
            )
            self.assertEqual(self.case("wrong", data=item, helper=helper), (1, b""))
            self.assertEqual(self.calls, "")

    def test_app_path(self):
        self.assertEqual(self.case("click", app=True), (0, b"A0-b_CdEF91\t7\n"))

    def test_once(self):
        self.assertEqual(self.case("click"), (0, b"A0-b_CdEF91\t7\n"))
        self.assertEqual(self.calls, "clicked\n")
        frames = [x.split("\t") for x in self.wire.splitlines() if x.startswith("D\t")]
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0][1], "video")
        self.assertEqual(frames[0][8], "media")
        self.assertEqual(frames[0][17], "3")
        self.assertTrue(self.wire.endswith("Q\n"))

    def test_explicit_only(self):
        for mode, expected in [("other", 1), ("wrong", 1), ("busy", 75), ("wait", 1)]:
            self.assertEqual(self.case(mode), (expected, b""))
            self.assertFalse(self.calls)
        self.assertEqual(self.case("click", arm=False), (2, b""))
        self.assertFalse(self.calls or self.wire)

    def test_cancel(self):
        self.assertEqual(self.case("cancel"), (1, b""))

    def test_invalid(self):
        for data in (
            GOOD.replace("7.925", "true"),
            GOOD.replace("7.925", "-1"),
            GOOD.replace("7.925", "604800.01"),
            GOOD.replace("true", "1"),
            GOOD.replace("A0-", "A0."),
            "invalid json",
        ):
            self.assertEqual(self.case("click", data), (1, b""))
        self.assertEqual(
            self.case("click", GOOD.replace("7.925", "0").replace("true", "false")),
            (0, b"A0-b_CdEF91\t0\n"),
        )


if __name__ == "__main__":
    unittest.main()
