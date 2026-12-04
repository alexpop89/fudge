import tempfile
import unittest
from pathlib import Path

from claude_projects.seen_store import SeenStore, cli_seen

A = "11111111-1111-4111-8111-111111111111"


class SeenStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = [1000.0]
        self.seen = SeenStore(Path(self.tmp.name) / "seen", clock=lambda: self.now[0])

    def tearDown(self):
        self.tmp.cleanup()

    def test_remembers_when_a_conversation_was_last_seen_across_panels(self):
        self.seen.mark(A)
        self.now[0] = 2000.0
        other_panel = SeenStore(Path(self.tmp.name) / "seen", clock=lambda: 9999.0)
        self.assertEqual(other_panel.last_seen(A), 1000.0)

    def test_a_conversation_seen_for_the_first_time_counts_as_seen_now(self):
        self.assertEqual(self.seen.last_seen(A), 1000.0)
        self.now[0] = 5000.0
        self.assertEqual(self.seen.last_seen(A), 1000.0)

    def test_malformed_ids_are_ignored(self):
        self.seen.mark("../escape")
        self.assertEqual(list((Path(self.tmp.name) / "seen").glob("*")) if (Path(self.tmp.name) / "seen").exists() else [], [])

    def test_the_command_line_marks_a_conversation_seen(self):
        self.assertEqual(cli_seen(A, self.seen), 0)
        self.assertEqual(cli_seen("../x", self.seen), 1)
        self.now[0] = 3000.0
        self.assertEqual(self.seen.last_seen(A), 1000.0)


if __name__ == "__main__":
    unittest.main()
