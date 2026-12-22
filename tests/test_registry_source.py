import json
import tempfile
import unittest
from pathlib import Path

from claude_projects.claude_registry import ClaudeRegistry
from claude_projects.moves import FollowingRegistry
from claude_projects.registry_source import RegistrySessionSource
from claude_projects.view_model import SessionSnapshot
from tests.support import FakeTranscripts

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"


class FakeRegistry:
    def __init__(self, *entries):
        self.entries = list(entries)

    def live_entries(self):
        return list(self.entries)


def entry(session_id, started, **fields):
    return dict({"sessionId": session_id, "cwd": "/p/webapp", "startedAt": started, "kind": "interactive"}, **fields)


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
    def listed(self, moves, *entries):
        source = RegistrySessionSource(FakeRegistry(*enumerate(entries, start=1)), FakeTranscripts(moves))
        return [snapshot.session_id for snapshot in source.snapshots()]

    def test_one_row_for_the_conversation_that_went_on_and_none_for_the_copy_left_in_its_tab(self):
        self.assertEqual(self.listed({A: B}, entry(A, 1), entry(B, 2, kind="bg")), [B])

    def test_one_started_in_the_background_is_listed_and_the_services_warm_spare_is_not(self):
        self.assertEqual(self.listed({}, entry(A, 1, kind="bg"), entry(B, 2, kind="bg", spare=True)), [A])

    def test_follows_more_than_one_move_and_hides_nothing_when_the_links_go_round_in_a_loop(self):
        self.assertEqual(self.listed({A: B, B: C}, entry(A, 1), entry(C, 2, kind="bg")), [C])
        self.assertEqual(self.listed({A: B, B: A}, entry(A, 1), entry(B, 2, kind="bg")), [A, B])

    def test_the_old_row_is_back_once_nothing_it_went_on_as_is_running(self):
        self.assertEqual(self.listed({A: B}, entry(A, 1)), [A])


class FollowingRegistryTest(unittest.TestCase):
    """A was moved on as B, and B as C: process 1 is still in A's tab, 2 runs B and 3 runs C."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        entries = {1: entry(A, 1), 2: entry(B, 2, kind="bg", jobId="22222222"), 3: entry(C, 3, kind="bg", jobId="33333333")}
        for pid, fields in entries.items():
            (Path(self.tmp.name) / f"{pid}.json").write_text(json.dumps(fields))
        self.alive = set(entries)
        registry = ClaudeRegistry(Path(self.tmp.name), alive=lambda pid: pid in self.alive)
        self.registry = FollowingRegistry(registry, FakeTranscripts({A: B, B: C}))

    def tearDown(self):
        self.tmp.cleanup()

    def shown(self, pid=1):
        return self.registry.entry_for_pid(pid)["sessionId"]

    def test_a_tab_left_behind_reads_as_the_latest_open_conversation_it_went_on_as(self):
        self.assertEqual(self.shown(), C)
        self.assertEqual(self.registry.entry_for_job("22222222")["sessionId"], C)  # so does a tab attached to B
        self.alive.discard(3)
        self.assertEqual(self.shown(), B)
        self.alive.discard(2)
        self.assertEqual(self.shown(), A)

    def test_knows_which_open_conversations_were_moved_on_to_one(self):
        self.assertEqual(sorted(self.registry.left_behind(C)), [A, B])
        self.assertEqual(self.registry.left_behind(A), [])
        self.alive.discard(1)
        self.assertEqual(self.registry.left_behind(C), [B])


if __name__ == "__main__":
    unittest.main()
