import unittest

from claude_projects.registry_source import RegistrySessionSource
from claude_projects.transcripts import Conversation
from claude_projects.view_model import SessionSnapshot

A = "11111111-1111-4111-8111-111111111111"
B = "22222222-2222-4222-8222-222222222222"


class FakeRegistry:
    def __init__(self, *entries):
        self.entries = list(entries)

    def live_entries(self):
        return list(self.entries)


class FakeTranscripts:
    def __init__(self, **titles):
        self.titles = titles

    def get(self, session_id):
        title = self.titles.get(session_id)
        return (Conversation(session_id, "/p", title, "prompt"), 0.0) if title else None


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


if __name__ == "__main__":
    unittest.main()
