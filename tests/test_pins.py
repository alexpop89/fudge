import json
import tempfile
import unittest
from pathlib import Path

from claude_projects.pins import PinnedConversations, PinStore, cli_pin
from claude_projects.transcripts import Conversation

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"


class PinStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "state" / "pins.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_pins_survive_a_restart_until_unpinned(self):
        store = PinStore(self.path)
        store.set(A, True)
        store.set(B, True)
        store.set(A, False)
        self.assertEqual(PinStore(self.path).ids(), {B})

    def test_a_missing_or_corrupt_file_means_no_pins_and_junk_ids_are_dropped(self):
        self.assertEqual(PinStore(self.path).ids(), set())
        self.path.parent.mkdir(parents=True)
        self.path.write_text("{not json")
        self.assertEqual(PinStore(self.path).ids(), set())
        self.path.write_text(json.dumps([A, "../evil", 7]))
        self.assertEqual(PinStore(self.path).ids(), {A})


class CliPinTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = PinStore(Path(self.tmp.name) / "pins.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_pins_and_unpins_from_the_command_line(self):
        self.assertEqual(cli_pin(A, "on", self.store), 0)
        self.assertEqual(self.store.ids(), {A})
        self.assertEqual(cli_pin(A, "off", self.store), 0)
        self.assertEqual(self.store.ids(), set())

    def test_refuses_a_bad_id_or_switch_without_writing(self):
        self.assertEqual([cli_pin("../x", "on", self.store), cli_pin(A, "yes", self.store)], [1, 1])
        self.assertEqual(self.store.ids(), set())


class FakePins:
    def __init__(self, *ids):
        self._ids = frozenset(ids)

    def ids(self):
        return self._ids


class FakeIndex:
    def __init__(self, *found):
        self.found, self.reads = list(found), 0

    def entries(self):
        self.reads += 1
        return list(self.found)


class RootOf:
    def root_for(self, cwd):
        return cwd.rsplit("/src", 1)[0]


def found(session_id, title, cwd, mtime):
    return Conversation(session_id, cwd, title, "prompt"), mtime


class PinnedConversationsTest(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.index = FakeIndex(found(A, "Old widget fix", "/p/pawpy/src", 100.0), found(B, "Paywall copy", "/p/pawpy", 300.0),
                               found(C, "Not pinned", "/p/byte", 400.0))
        self.pinned = PinnedConversations(FakePins(A, B), self.index, RootOf(), clock=lambda: self.now[0])

    def test_closed_pinned_conversations_come_newest_first_under_their_project(self):
        rows = self.pinned.closed(live=set())
        self.assertEqual([(root, row["name"]) for root, row in rows], [("/p/pawpy", "Paywall copy"), ("/p/pawpy", "Old widget fix")])
        self.assertEqual(rows[0][1], {"id": B, "conversation": B, "name": "Paywall copy", "status": "closed", "pinned": True,
                                      "updated": 300, "since": None, "shortcut": "", "order": 10_000, "agents": []})

    def test_open_ones_are_left_to_the_live_rows(self):
        self.assertEqual([row["id"] for _, row in self.pinned.closed(live={B})], [A])

    def test_knows_which_conversations_are_pinned(self):
        self.assertTrue(self.pinned.is_pinned(A))
        self.assertFalse(self.pinned.is_pinned(C))

    def test_rereads_the_transcripts_at_most_every_fifteen_seconds(self):
        self.pinned.closed(live=set())
        self.now[0] += 10
        self.pinned.closed(live=set())
        self.assertEqual(self.index.reads, 1)
        self.now[0] += 6
        self.pinned.closed(live=set())
        self.assertEqual(self.index.reads, 2)


if __name__ == "__main__":
    unittest.main()
