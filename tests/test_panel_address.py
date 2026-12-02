import json
import stat
import tempfile
import unittest
from pathlib import Path

from claude_projects.panel_address import PanelAddress

TOKEN = "raVFcSUzJHOiHH0hqCZuYJo1"


class PanelAddressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "nested" / "panel-address.json"
        self.address = PanelAddress(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_nothing_saved_means_a_fresh_random_address(self):
        self.assertEqual(self.address.load(), (0, ""))

    def test_remembers_port_and_token_readable_only_by_you(self):
        self.address.save(f"http://127.0.0.1:51608/{TOKEN}/")
        self.assertEqual(self.address.load(), (51608, TOKEN))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_corrupt_or_tampered_files_give_a_fresh_address(self):
        self.path.parent.mkdir(parents=True)
        for text in ("{not json", "[]", json.dumps({"port": 80, "token": TOKEN}),
                     json.dumps({"port": 51608, "token": "../../etc"}), json.dumps({"port": "51608", "token": TOKEN})):
            with self.subTest(text=text):
                self.path.write_text(text)
                self.assertEqual(self.address.load(), (0, ""))


if __name__ == "__main__":
    unittest.main()
