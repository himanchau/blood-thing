"""Synthetic provisioner. No real connections, secret files or radio."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __package__:
    from . import wireless as w
else:
    import wireless as w


class Wireless(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(
            patch.multiple(
                w, LOCAL=folder, RADIO=folder / "radio.json", MARKER=folder / "marker"
            )
        )
        self.enterContext(patch.object(w, "prepare"))
        self.calls = self.enterContext(patch.object(w, "invoke"))
        self.responses = [
            "(<'15:24:43:56:67:AB'>,)",
            "/var/blood-thing/pair-123ABC",
            "",
            "PAIRED",
            "",
        ]
        w.mark("test")

    def test_provision_only_one_usb_identity_and_revoke(self):
        self.calls.side_effect = self.responses
        with self.assertRaises(RuntimeError):
            w.provision("adb", "other")
        self.calls.assert_not_called()
        w.provision("adb", "test")
        self.assertNotIn(w.RADIO.read_text(), str(self.calls.call_args_list))
        self.calls.side_effect = ["DISABLED"]
        w.disable("adb", "test")
        self.assertFalse(w.RADIO.exists())

    def test_incomplete_transfer_does_not_publish_credentials(self):
        self.responses[3] = "error"
        self.calls.side_effect = self.responses
        with self.assertRaises(RuntimeError):
            w.provision("adb", "test")
        self.assertFalse(w.RADIO.exists())
        self.assertIn("rmdir", self.calls.call_args.args[-1])

    def test_address_must_be_unambiguous(self):
        self.calls.return_value = "00:00:00:00:00:00"
        with self.assertRaises(RuntimeError):
            w.provision("adb", "test")
        self.calls.assert_called_once()
