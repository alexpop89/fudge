import io
import json
import tempfile
from contextlib import redirect_stdout
import unittest
from pathlib import Path

from claude_projects.local_core import LocalCore, LocalPaths
from claude_projects.pane_snapshot import build_snapshot, print_history, resume_command, write_cache
from claude_projects.pins import PinStore
from tests.support import cli_user, write_transcript

LIVE = "11111111-1111-4111-8111-111111111111"
PINNED = "22222222-2222-4222-8222-222222222222"
OTHER = "33333333-3333-4333-8333-333333333333"


class BuildSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        work = base / "webapp"
        work.mkdir()
        self.paths = LocalPaths(registry=base / "sessions", projects=base / "projects", status=base / "status",
                                pins=base / "pins.json", usage=base / "usage.json", home=str(base))
        self.paths.registry.mkdir()
        (self.paths.registry / "4242.json").write_text(json.dumps({"pid": 4242, "sessionId": LIVE, "cwd": str(work),
                                                                   "kind": "interactive", "status": "idle"}))
        for session_id, title in ((LIVE, "Fix login"), (PINNED, "Old checkout bug"), (OTHER, "Unrelated")):
            write_transcript(self.paths.projects, session_id, [cli_user("p", cwd=str(work)), {"type": "ai-title", "aiTitle": title}])
        PinStore(self.paths.pins).set(PINNED, True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_open_sessions_and_pinned_conversations_with_their_titles(self):
        snapshot = build_snapshot(self.paths, alive=lambda pid: pid == 4242)
        rows = [(s["name"], s["status"]) for p in snapshot["projects"] for s in p["sessions"]]
        self.assertEqual(rows, [("Fix login", "idle"), ("Old checkout bug", "closed")])
        self.assertIn("usage", snapshot)

    def test_reads_only_the_transcripts_it_needs(self):
        read = []
        build_snapshot(self.paths, alive=lambda pid: pid == 4242, reader=lambda path: read.append(Path(path).stem))
        self.assertEqual(sorted(read), sorted([LIVE, PINNED]))


class ResumeCommandTest(BuildSnapshotTest):
    def resume(self, session_id):
        return resume_command(session_id, self.paths, alive=lambda pid: pid == 4242)

    def test_the_command_to_resume_a_closed_conversation_in_its_folder(self):
        command, problem = self.resume(PINNED)
        self.assertEqual(problem, "")
        self.assertTrue(command.startswith("cd ") and command.endswith(f" && claude --resume {PINNED}"))

    def test_open_unknown_or_malformed_conversations_are_refused(self):
        self.assertEqual(self.resume(LIVE), ("", "That conversation is already open."))
        self.assertEqual(self.resume("44444444-4444-4444-8444-444444444444"), ("", "Can't find that conversation."))
        self.assertEqual(self.resume("../x"), ("", "Can't find that conversation."))


class PrintHistoryTest(BuildSnapshotTest):
    def test_older_conversations_leave_out_open_and_pinned_ones_and_are_cached_for_other_sessions(self):
        path, out = Path(self.tmp.name) / "pane-history.json", io.StringIO()
        with redirect_stdout(out):
            print_history(LocalCore(self.paths, alive=lambda pid: pid == 4242), path)
        printed = json.loads(out.getvalue())
        self.assertEqual([(row["id"], row["title"]) for row in printed["conversations"]], [(OTHER, "Unrelated")])
        self.assertEqual(json.loads(path.read_text())["conversations"], printed["conversations"])


class MovedConversationTest(unittest.TestCase):
    """PINNED was open in a terminal, then moved to the background as NEW; its process stays in its tab, idle."""

    setUp, tearDown = BuildSnapshotTest.setUp, BuildSnapshotTest.tearDown

    def move(self):
        moved = {"type": "continued-in", "sessionId": PINNED, "continuedInSessionId": OTHER}
        write_transcript(self.paths.projects, PINNED, [cli_user("p", cwd=self.tmp.name), moved])
        (self.paths.registry / "4243.json").write_text(json.dumps({"sessionId": PINNED, "cwd": self.tmp.name,
                                                                   "kind": "interactive", "status": "idle",
                                                                   "parkedJobId": "33333333"}))
        (self.paths.registry / "4244.json").write_text(json.dumps({"sessionId": OTHER, "cwd": self.tmp.name, "jobId": "33333333",
                                                                   "kind": "bg", "entrypoint": "cli", "status": "busy"}))

    def rows(self, *alive):
        snapshot = build_snapshot(self.paths, alive=lambda pid: pid in alive)
        return sorted((s["conversation"], s["status"], s["pinned"]) for p in snapshot["projects"] for s in p["sessions"])

    def test_while_it_runs_the_command_for_it_attaches_and_never_resumes(self):
        self.move()
        command = resume_command(OTHER, self.paths, alive=lambda pid: True)
        self.assertEqual(command, ("command claude attach 33333333", ""))

    def test_one_pinned_row_for_it_with_its_live_state_and_one_closed_once_it_is_gone(self):
        self.move()
        self.assertEqual(self.rows(4243, 4244), [(OTHER, "working", True)])
        self.assertEqual(self.rows(), [(OTHER, "closed", True)])


class WriteCacheTest(unittest.TestCase):
    def test_stamps_the_time_and_replaces_the_file_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pane-state.json"
            write_cache({"projects": []}, path, clock=lambda: 1234.5)
            self.assertEqual(json.loads(path.read_text()), {"at": 1234.5, "projects": []})
            self.assertEqual([p.name for p in Path(tmp).iterdir()], ["pane-state.json"])


if __name__ == "__main__":
    unittest.main()
