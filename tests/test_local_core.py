"""The terminal panel's core over temporary copies of Claude Code's files: registry, transcripts, hook status."""
import json
import tempfile
import unittest
from pathlib import Path

from claude_projects.hook import handle
from claude_projects.local_core import LocalCore, LocalPaths
from claude_projects.seen_store import SeenStore
from claude_projects.status_store import StatusStore
from tests.support import cli_user, write_transcript

LIVE = "11111111-1111-4111-8111-111111111111"
CLOSED = "22222222-2222-4222-8222-222222222222"


class LocalCoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.workdir = base / "webapp"
        self.workdir.mkdir()
        paths = LocalPaths(registry=base / "sessions", projects=base / "projects", status=base / "status",
                           pins=base / "pins.json", usage=base / "usage.json", home=str(base), seen=base / "seen")
        paths.registry.mkdir()
        (paths.registry / "4242.json").write_text(json.dumps({"pid": 4242, "sessionId": LIVE, "cwd": str(self.workdir),
                                                              "kind": "interactive", "status": "busy"}))
        write_transcript(paths.projects, LIVE, [cli_user("fix login", cwd=str(self.workdir)), {"type": "ai-title", "aiTitle": "Fix login"}])
        write_transcript(paths.projects, CLOSED, [cli_user("old bug", cwd=str(self.workdir))])
        self.paths = paths
        self.core = LocalCore(paths, alive=lambda pid: pid in (4242, 4243))  # 4243: only the tests that register it

    def tearDown(self):
        self.tmp.cleanup()

    def sessions(self):
        return {s["id"]: s for p in self.core.state()["projects"] for s in p["sessions"]}

    def test_lists_every_running_claude_session_with_its_status_and_title(self):
        session = self.sessions()[LIVE]
        self.assertEqual((session["name"], session["status"], session["shortcut"]), ("Fix login", "working", ""))

    def test_finished_follows_the_seen_marks_every_panel_shares(self):
        entry = json.loads((self.paths.registry / "4242.json").read_text())
        (self.paths.registry / "4242.json").write_text(json.dumps(dict(entry, status="idle", statusUpdatedAt=2_000_000)))
        SeenStore(self.paths.seen, clock=lambda: 1000.0).mark(LIVE)
        self.assertEqual(self.sessions()[LIVE]["status"], "done")
        SeenStore(self.paths.seen, clock=lambda: 3000.0).mark(LIVE)
        self.assertEqual(self.sessions()[LIVE]["status"], "idle")

    def test_marking_seen_here_is_seen_by_the_other_panels(self):
        self.core.mark_seen(LIVE)
        self.assertGreater(SeenStore(self.paths.seen, clock=lambda: 0.0).last_seen(LIVE), 0.0)

    def test_shows_subagents_the_hook_filed_under_claudes_session_id(self):
        handle({"hook_event_name": "SubagentStart", "session_id": LIVE, "agent_id": "a1", "agent_type": "Explore"}, {},
               StatusStore(self.paths.status))
        self.assertEqual([a["type"] for a in self.sessions()[LIVE]["agents"]], ["Explore"])

    def test_pinning_moves_a_closed_conversation_from_older_into_its_project(self):
        self.assertIn(CLOSED, [row["id"] for row in self.core.history()["conversations"]])
        self.core.pin(CLOSED, True)
        self.assertEqual(self.sessions()[CLOSED]["status"], "closed")
        self.assertNotIn(CLOSED, [row["id"] for row in self.core.history()["conversations"]])

    def test_a_pinned_conversation_that_was_moved_is_unpinned_from_what_it_went_on_as(self):
        new = "44444444-4444-4444-8444-444444444444"
        moved = {"type": "continued-in", "sessionId": CLOSED, "continuedInSessionId": new}
        write_transcript(self.paths.projects, CLOSED, [cli_user("old bug", cwd=str(self.workdir)), moved])
        write_transcript(self.paths.projects, new, [cli_user("old bug", cwd=str(self.workdir))])
        self.core.pin(CLOSED, True)
        self.assertEqual(sorted(self.sessions()), sorted([LIVE, new]))
        self.assertNotIn(new, [row["id"] for row in self.core.history()["conversations"]])
        self.core.pin(new, False)
        self.assertEqual(list(self.sessions()), [LIVE])

    def test_resume_command_for_a_closed_conversation(self):
        command, problem = self.core.resume_command(CLOSED)
        self.assertEqual((command, problem), (f"cd {self.workdir} && claude --resume {CLOSED}", ""))

    def test_a_live_background_conversation_is_attached_to_never_resumed(self):
        entry = json.loads((self.paths.registry / "4242.json").read_text())
        (self.paths.registry / "4242.json").write_text(json.dumps(dict(entry, kind="bg", jobId="11111111")))
        self.assertEqual(self.core.resume_command(LIVE), ("command claude attach 11111111", ""))

    def test_resume_refuses_open_unknown_or_vanished_conversations(self):
        self.assertEqual(self.core.resume_command(LIVE), ("", "That conversation is already open."))
        self.assertEqual(self.core.resume_command("33333333-3333-4333-8333-333333333333")[1], "Can't find that conversation.")
        self.workdir.rename(self.workdir.with_name("moved"))
        self.assertEqual(self.core.resume_command(CLOSED)[1], "That conversation's folder no longer exists.")

    def test_leaves_notifications_for_iterm_sessions_to_a_running_iterm_panel(self):
        handle({"hook_event_name": "Stop", "session_id": LIVE}, {"ITERM_SESSION_ID": "w0t0p0:GUID-1"}, StatusStore(self.paths.status))
        self.assertTrue(self.core.should_notify(LIVE, iterm_panel_running=False))
        self.assertFalse(self.core.should_notify(LIVE, iterm_panel_running=True))
        handle({"hook_event_name": "Stop", "session_id": LIVE}, {}, StatusStore(self.paths.status))
        self.assertTrue(self.core.should_notify(LIVE, iterm_panel_running=True))

    def test_a_moved_conversation_shown_in_an_iterm_tab_is_left_to_the_iterm_panel_too(self):
        new = "44444444-4444-4444-8444-444444444444"
        handle({"hook_event_name": "Stop", "session_id": LIVE}, {"ITERM_SESSION_ID": "w0t0p0:GUID-1"}, StatusStore(self.paths.status))
        entry = json.loads((self.paths.registry / "4242.json").read_text())
        (self.paths.registry / "4242.json").write_text(json.dumps(dict(entry, parkedJobId="44444444")))
        (self.paths.registry / "4243.json").write_text(json.dumps({"sessionId": new, "kind": "bg", "jobId": "44444444"}))
        self.assertFalse(self.core.should_notify(new, iterm_panel_running=True))
        self.assertTrue(self.core.should_notify(new, iterm_panel_running=False))


if __name__ == "__main__":
    unittest.main()
