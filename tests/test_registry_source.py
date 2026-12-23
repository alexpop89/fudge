import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.claude_registry import ClaudeRegistry
from claude_projects.moves import FollowingRegistry
from claude_projects.registry_source import RegistrySessionSource
from claude_projects.view_model import SessionSnapshot
from tests.support import FakeTranscripts

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"
JOB = "22222222"


class FakeRegistry(ClaudeRegistry):
    """The real registry over entries held here."""

    def __init__(self, *entries):
        self.entries = list(entries)

    def live_entries(self):
        return list(self.entries)


def entry(session_id, started, **fields):
    return dict({"sessionId": session_id, "cwd": "/p/webapp", "startedAt": started, "kind": "interactive"}, **fields)


def background(session_id, started, **fields):
    """What the background service runs as job JOB."""
    return entry(session_id, started, **dict({"kind": "bg", "jobId": JOB}, **fields))


class RegistrySessionSourceTest(unittest.TestCase):
    def test_every_running_session_oldest_first_titled_from_its_transcript(self):
        registry = FakeRegistry((9, entry(B, 200, name="webapp-b1")), (7, entry(A, 100)))
        snapshots = RegistrySessionSource(registry, FakeTranscripts(**{A: "Fix login redirect"})).snapshots()
        self.assertEqual(snapshots, [SessionSnapshot(A, "Fix login redirect", "/p/webapp", "", 7),
                                     SessionSnapshot(B, "webapp-b1", "/p/webapp", "", 9)])

    def test_skips_headless_runs_and_malformed_ids(self):
        # Background `claude -p` runs (Hippo's memory extraction, Fudge's own naming) register as interactive, but
        # with an SDK entrypoint; they are not sessions you work in.
        headless = entry(B, 1, entrypoint="sdk-cli", name="pawpy-c8")
        registry = FakeRegistry((1, headless), (2, entry("../x", 2)), (3, {"cwd": "/p"}))
        self.assertEqual(RegistrySessionSource(registry, FakeTranscripts()).snapshots(), [])

    def test_untitled_and_unnamed_sessions_are_called_claude(self):
        snapshots = RegistrySessionSource(FakeRegistry((7, entry(A, 1))), FakeTranscripts()).snapshots()
        self.assertEqual(snapshots[0].name, "Claude")


class MovedToTheBackgroundTest(unittest.TestCase):
    def listed(self, *entries):
        source = RegistrySessionSource(FakeRegistry(*enumerate(entries, start=1)), FakeTranscripts())
        return [snapshot.session_id for snapshot in source.snapshots()]

    def test_one_row_for_the_background_conversation_and_none_for_the_process_parked_on_it(self):
        self.assertEqual(self.listed(entry(A, 1, parkedJobId=JOB), background(B, 2)), [B])

    def test_a_process_that_is_not_parked_keeps_its_row_as_an_old_conversation_resumed_by_hand_does(self):
        self.assertEqual(self.listed(entry(A, 1), background(B, 2)), [A, B])

    def test_the_parked_process_reads_as_itself_once_its_background_conversation_is_gone(self):
        self.assertEqual(self.listed(entry(A, 1, parkedJobId=JOB)), [A])

    def test_one_started_in_the_background_is_listed_and_the_warm_spare_is_neither_listed_nor_parked_on(self):
        spare = background(B, 2, spare=True)
        self.assertEqual(self.listed(entry(A, 1, parkedJobId=JOB), spare, entry(C, 3, kind="bg")), [A, C])

    def test_no_row_is_hidden_by_a_parked_id_that_is_not_text_or_on_a_background_process(self):
        self.assertEqual(self.listed(entry(A, 1, parkedJobId=[JOB]), background(B, 2, parkedJobId=JOB)), [A, B])


class FollowingRegistryTest(unittest.TestCase):
    """Process 1 is parked in A's tab on the background conversation B, which process 2 runs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.register(1, entry(A, 1, parkedJobId=JOB))
        self.register(2, background(B, 2))
        self.alive = {1, 2}
        self.registry = FollowingRegistry(ClaudeRegistry(Path(self.tmp.name), alive=lambda pid: pid in self.alive))

    def tearDown(self):
        self.tmp.cleanup()

    def register(self, pid, fields):
        (Path(self.tmp.name) / f"{pid}.json").write_text(json.dumps(fields))

    def shown(self):
        return self.registry.entry_for_pid(1)["sessionId"]

    def test_a_parked_tab_reads_as_the_background_conversation_through_a_clear_until_it_is_gone(self):
        self.assertEqual(self.shown(), B)
        self.register(2, background(C, 2))  # /clear: a new session id under the same job
        self.assertEqual((self.shown(), self.registry.entry_for_job(JOB)["sessionId"]), (C, C))
        self.alive.discard(2)
        self.assertEqual(self.shown(), A)

    def test_knows_which_open_conversations_are_parked_on_one(self):
        self.assertEqual((self.registry.left_behind(B), self.registry.left_behind(A)), ([A], []))
        self.alive.discard(1)
        self.assertEqual(self.registry.left_behind(B), [])

    def test_finds_them_in_one_listing_of_the_registry(self):
        # F-FBC-CR-003: asking about each parked tab again read the registry once per entry
        listing = ClaudeRegistry.live_entries
        with mock.patch.object(ClaudeRegistry, "live_entries", autospec=True, side_effect=listing) as listed:
            self.registry.left_behind(B)
        self.assertEqual(listed.call_count, 1)


if __name__ == "__main__":
    unittest.main()
