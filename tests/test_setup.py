"""Studio remembers only nonsecret form fields in a private per-user file."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from pilot.studio import Desk


class TestSetup(unittest.TestCase):
    def test_private_settings(self):
        with tempfile.TemporaryDirectory() as home, patch.object(Path, "home", return_value=Path(home)):
            desk = Desk()
            self.assertEqual(desk.request("init", {})["last"], {})
            desk.request("autosave", dict(partner="John", origin="https://example.org/play",
                                          model="test", provider="remote", key="secret", invite="private",
                                          consent="true", remember="true", history="messages",
                                          endpoint="https://user:password@example.org/chat?token=hidden"))
            self.assertEqual(Desk().request("init", {})["last"],
                             dict(partner="John", origin="https://example.org", model="test", provider="remote"))
            self.assertNotIn("secret", desk.setup.read_text())
            desk.setup.write_text("bad config")
            self.assertEqual(Desk().request("init", {})["last"], {})
            desk.request("autosave", dict(partner="David"))
            self.assertEqual(Desk().request("init", {})["last"], dict(partner="David"))
