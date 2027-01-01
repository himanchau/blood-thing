"""Offline fixtures only. No USB, network, toolkit or Python installs."""

import hashlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

if __package__:
    from . import provision as p
else:
    import provision as p


def target(product):
    return SimpleNamespace(idVendor=0x1B8E, idProduct=0xC003, product=product)


class UsbTests(unittest.TestCase):
    def test_classify(self):
        unrelated = SimpleNamespace(idVendor=1, idProduct=1)
        normal = SimpleNamespace(idVendor=0x18D1, idProduct=0x4E40)
        gx = target("GX-CHIP")
        m8 = target("M8-CHIP")
        self.assertEqual(p.classify([unrelated]), "absent")
        self.assertEqual(p.classify([gx, unrelated]), "bootrom")
        self.assertEqual(p.classify([m8]), "burn")
        for devices in (
            [gx, normal],
            [gx, gx],
            [gx, m8],
            [target(None)],
            [target("Unknown")],
        ):
            with self.subTest(devices=devices):
                self.assertEqual(p.classify(devices), "ambiguous")

    @patch.object(p.subprocess, "run")
    @patch.object(p, "detect")
    def test_prepare_calls_only_temporary_vendor_mode(self, detect, run):
        detect.side_effect = ["bootrom", "burn"]
        self.assertEqual(p.prepare(), "burn")
        run.assert_called_once()
        self.assertEqual(
            run.call_args.args[0][-2:], [p.TOOL / "superbird_tool.py", "--burn_mode"]
        )
        self.assertTrue(run.call_args.kwargs["check"])

    @patch.object(p.subprocess, "run")
    @patch.object(p, "detect")
    def test_prepare_stops_on_bad_initial_or_final_state(self, detect, run):
        for mode in ("absent", "ambiguous", "burn"):
            detect.return_value = mode
            with self.assertRaises(p.ProvisionError):
                p.prepare()
        run.assert_not_called()
        detect.side_effect = ["bootrom", "absent"]
        with self.assertRaises(p.ProvisionError):
            p.prepare()
        run.assert_called_once()


class FilesTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.data = b"opaque firmware bytes"
        self.digest = hashlib.sha256(self.data).hexdigest()
        self.archive = self.root / "thinglabs.zip"
        self.enterContext(
            patch.multiple(
                p,
                ROOT=self.root,
                ARCHIVE=self.archive,
                SIZE=len(self.data),
                SHA256=self.digest,
            )
        )
        self.fetch = self.enterContext(patch.object(p.urllib.request, "urlopen"))

    def serve(self, data, url=p.URL):
        response = io.BytesIO(data)
        response.geturl = lambda: url
        self.fetch.return_value = response

    def test_verified_download_only_and_cache_hit(self):
        self.serve(self.data)
        p.download()
        self.assertEqual(self.archive.read_bytes(), self.data)
        self.assertEqual(list(self.root.iterdir()), [self.archive])
        p.download()
        self.fetch.assert_called_once()
        self.assertIn(
            "8.9.2-thinglabs_norndis.zip", self.fetch.call_args.args[0].full_url
        )

    def test_bad_download_never_publishes_partial_archive(self):
        for data in (self.data[:-1], self.data + b"x", b"x" * len(self.data)):
            self.serve(data)
            with self.assertRaises(p.ProvisionError):
                p.download()
            self.assertEqual(list(self.root.iterdir()), [])
        self.serve(self.data, "http://example.invalid")
        with self.assertRaises(p.ProvisionError):
            p.download()
        self.assertFalse(self.archive.exists())

    def test_changed_cache_stops_without_overwrite(self):
        corrupt = b"x" * len(self.data)
        self.archive.write_bytes(corrupt)
        with self.assertRaisesRegex(p.ProvisionError, "SHA-256"):
            p.download()
        self.fetch.assert_not_called()
        self.assertEqual(self.archive.read_bytes(), corrupt)

    @patch.object(p.subprocess, "run")
    def test_tool_revision_and_content_are_independent_pins(self, run):
        (self.root / ".git").mkdir()
        source = self.root / "sample.py"
        source.write_bytes(self.data)
        run.return_value = subprocess.CompletedProcess([], 0, stdout="wrong-rev")
        with patch.object(p, "TOOL_HASHES", {source.name: self.digest}):
            with self.assertRaisesRegex(p.ProvisionError, "revision"):
                p.verify_tool(self.root)
            run.return_value.stdout = p.REV
            p.verify_tool(self.root)
            source.write_bytes(b"changed")
            with self.assertRaisesRegex(p.ProvisionError, "SHA-256"):
                p.verify_tool(self.root)

    @patch.object(p, "verify")
    @patch.object(p, "verify_tool")
    @patch.object(p.subprocess, "run")
    def test_setup_pins_checkouts_and_stays_local(self, run, verify_tool, verify):
        tool = self.root / "superbird-tool"
        venv = self.root / ".venv"
        python = venv / "bin/python"

        def stage(args, **kwargs):
            if args[1] == "init":
                args[-1].mkdir()

        run.side_effect = stage
        with patch.multiple(p, TOOL=tool, VENV=venv, PYTHON=python):
            p.setup()
        commands = [item.args[0] for item in run.call_args_list]
        self.assertEqual(commands[1][-2:], [p.REPO, p.REV])
        self.assertEqual(commands[-2][-2:], ["venv", venv])
        self.assertEqual(commands[-1][0], python)
        for repo, rev in p.DEPS.values():
            self.assertIn(f"git+https://github.com/{repo}@{rev}", commands[-1])
        verify_tool.assert_called_with(tool)
        verify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
