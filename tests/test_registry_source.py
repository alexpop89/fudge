import unittest

from claude_projects.registry_source import RegistrySessionSource
from claude_projects.transcripts import Conversation
from claude_projects.view_model import SessionSnapshot

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"
C = "33333333-3333-4333-8333-333333333333"


class FakeRegistry:
    def __init__(self, *entries):
        self.entries = list(entries)

    def live_entries(self):
        return list(self.entries)


class FakeTranscripts:
    """moves: the ids each conversation's transcript says it went on as."""

    def __init__(self, moves=None, **titles):
        self.moves, self.titles = moves or {}, titles

    def get(self, session_id):
        title = self.titles.get(session_id, "moved" if session_id in self.moves else "")
        moved = self.moves.get(session_id, "")
        return (Conversation(session_id, "/p", title, "prompt", continued_in=moved), 0.0) if title else None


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


if __name__ == "__main__":
    unittest.main()
