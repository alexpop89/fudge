import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.claude_registry import ClaudeRegistry
from claude_projects.moves import FollowingRegistry
from claude_projects.seen_store import SeenStore
from claude_projects.session_details import Details, DetailsLookup
from claude_projects.status_store import StatusStore
from claude_projects.view_model import SessionSnapshot
from tests.support import SID, FakeRegistry, FakeStore, end_notice, iso_time, write_transcript

OLD, NEW, BUILD, GONE = (f"{digit * 8}-{digit * 4}-4{digit * 3}-8{digit * 3}-{digit * 12}" for digit in "1234")
SNAPSHOT = SessionSnapshot("s1", "Chat", "/terminal/cwd", pid=42)
USER_ENTRY = {"status": "busy", "cwd": "/p/pawpy", "name": "pawpy general fixes", "nameSource": "user"}


class FakeSeen:
    """Every conversation was last seen at `at`."""

    def __init__(self, at=0.0):
        self.at = at

    def last_seen(self, conversation_id):
        return self.at


def details(entry=None, record=None, snapshot=SNAPSHOT, agents=None, seen_at=10**12):
    registry = FakeRegistry({42: entry} if entry is not None else {})
    store = FakeStore({"s1": record} if record else {}, {"s1": agents or {}})
    return DetailsLookup(store, registry, FakeSeen(seen_at)).details_for(snapshot)


class DetailsLookupTest(unittest.TestCase):
    def test_registry_wins_over_hook_and_terminal(self):
        result = details(USER_ENTRY, {"status": "idle", "project_dir": "/other"})
        self.assertEqual(result, Details("pawpy general fixes", "working", "/p/pawpy"))

    def test_derived_registry_name_keeps_the_terminal_title(self):
        self.assertEqual(details(dict(USER_ENTRY, name="byte-d5", nameSource="derived")).name, "Chat")

    def test_a_tab_attached_to_a_background_session_reads_as_that_conversation(self):
        bg = dict(USER_ENTRY, sessionId=SID, jobId="38185197")
        registry = FakeRegistry({7: bg})  # the tab's own process, pid 42, has no entry
        attached = SessionSnapshot("s1", "Chat", "/terminal/cwd", pid=42, attached="38185197")
        result = DetailsLookup(FakeStore(), registry, FakeSeen()).details_for(attached)
        self.assertEqual((result.conversation_id, result.status, result.project_dir), (SID, "working", "/p/pawpy"))

    def test_falls_back_to_hook_record_without_registry(self):
        result = details(None, {"status": "waiting", "project_dir": "/p/pawpy"})
        self.assertEqual(result, Details("Chat", "waiting", "/p/pawpy"))

    def test_unrecognised_registry_status_falls_back_to_hook(self):
        self.assertEqual(details(dict(USER_ENTRY, status="compacting"), {"status": "working"}).status, "working")

    def test_nothing_known(self):
        self.assertEqual(details(), Details("Chat", "unknown", "/terminal/cwd"))

    def test_non_string_registry_cwd_is_ignored(self):
        self.assertEqual(details(dict(USER_ENTRY, cwd=7)).project_dir, "/terminal/cwd")

    def test_session_without_pid_uses_hook_and_terminal(self):
        no_pid = SessionSnapshot("s1", "Chat", "/terminal/cwd")
        self.assertEqual(details(USER_ENTRY, {"status": "idle"}, no_pid), Details("Chat", "idle", "/terminal/cwd"))


    def test_registry_status_began_when_the_registry_says(self):
        self.assertEqual(details(dict(USER_ENTRY, statusUpdatedAt=1795591922743)).since, 1795591922.743)

    def test_hook_status_began_at_the_last_hook_write(self):
        self.assertEqual(details(None, {"status": "waiting", "updated": 1700000000.5}).since, 1700000000.5)

    def test_unreadable_status_times_are_unknown(self):
        self.assertIsNone(details(dict(USER_ENTRY, statusUpdatedAt="soon")).since)
        self.assertIsNone(details(None, {"status": "waiting", "updated": True}).since)
        self.assertIsNone(details().since)

    def test_a_session_that_went_idle_after_you_last_saw_it_is_done(self):
        idle = dict(USER_ENTRY, status="idle", sessionId="c-1", statusUpdatedAt=2_000_000)
        self.assertEqual(details(idle, seen_at=1000.0).status, "done")
        self.assertEqual(details(idle, seen_at=3000.0).status, "idle")

    def test_only_an_idle_session_with_a_known_conversation_can_be_done(self):
        self.assertEqual(details(dict(USER_ENTRY, sessionId="c-1", statusUpdatedAt=2_000_000), seen_at=0.0).status, "working")
        self.assertEqual(details(dict(USER_ENTRY, status="idle", statusUpdatedAt=2_000_000), seen_at=0.0).status, "idle")
        shell = dict(USER_ENTRY, status="shell", sessionId="c-1", statusUpdatedAt=2_000_000)
        self.assertEqual(details(shell, seen_at=0.0).status, "background")

    def test_a_conversation_first_read_at_work_is_noted_then_so_its_first_finish_shows(self):
        now, registry = [1000.0], FakeRegistry({42: dict(USER_ENTRY, sessionId=SID)})
        with tempfile.TemporaryDirectory() as directory:
            lookup = DetailsLookup(FakeStore(), registry, SeenStore(Path(directory), clock=lambda: now[0]))
            lookup.details_for(SNAPSHOT)
            now[0] = 3000.0  # it finished at 2000, with nobody looking
            registry.entries[42] = dict(USER_ENTRY, sessionId=SID, status="idle", statusUpdatedAt=2_000_000)
            self.assertEqual(lookup.details_for(SNAPSHOT).status, "done")

    def test_knows_which_conversation_the_session_holds(self):
        self.assertEqual(details(dict(USER_ENTRY, sessionId="c-registry"), {"claude_session_id": "c-hook"}).conversation_id, "c-registry")
        self.assertEqual(details(None, {"status": "idle", "claude_session_id": "c-hook"}).conversation_id, "c-hook")
        self.assertEqual(details().conversation_id, "")

    def test_lists_the_sessions_running_subagents(self):
        agents = {"a1": {"type": "Explore", "started": 100.0}}
        self.assertEqual([agent["id"] for agent in details(agents=agents).agents], ["a1"])


class FinishedShellsTest(unittest.TestCase):
    """A real status folder, with the transcript that holds Claude's end notices beside it."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = StatusStore(self.dir / "status")
        self.transcript = str(write_transcript(self.dir, SID, [end_notice("b1")]))

    def tearDown(self):
        self.tmp.cleanup()

    def shell(self, key, task_id):
        self.store.child(key).write(task_id, {"type": "shell", "started": 1.0, "transcript": self.transcript})

    def details(self, entry):
        return DetailsLookup(self.store, FakeRegistry({42: entry}), FakeSeen()).details_for(SNAPSHOT)

    def test_a_shell_the_transcript_says_ended_goes_from_the_readers_folder_and_the_conversations(self):
        # the reader also prunes the conversation's own folder, so the shell cannot reappear in another panel
        for key, task_id in (("s1", "b1"), (SID, "b1"), ("s1", "b2")):
            self.shell(key, task_id)
        result = self.details(dict(USER_ENTRY, sessionId=SID))
        self.assertEqual([agent["id"] for agent in result.agents], ["b2"])
        self.assertEqual(list(self.store.child("s1").records()), ["b2"])
        self.assertEqual(self.store.child(SID).records(), {})

    def test_an_agent_the_transcript_says_was_stopped_goes_too_when_no_hook_reported_it(self):
        stopped = write_transcript(self.dir, SID, [end_notice("a1", "killed", timestamp=iso_time(time.time() + 60))])
        for task_id in ("a1", "a2"):
            self.store.child("s1").write(task_id, {"type": "Explore", "started": 1.0, "transcript": str(stopped)})
        result = self.details(dict(USER_ENTRY, sessionId=SID))
        self.assertEqual([agent["id"] for agent in result.agents], ["a2"])

    def test_a_session_with_no_known_conversation_prunes_only_its_own_folder(self):
        self.shell("s1", "b1")
        self.assertEqual(self.details(USER_ENTRY).agents, ())
        self.assertEqual(self.store.child("s1").records(), {})


class MovedConversationTest(unittest.TestCase):
    """OLD was moved to the background as NEW: process 42 stays in its tab, idle and parked on NEW's job, which process
    43 runs. A real status folder and registry."""

    TAB = SessionSnapshot("tab", "Chat", "/terminal/cwd", pid=42)
    ROW = SessionSnapshot(NEW, "Chat", "/p/pawpy", pid=43)  # as the registry list reports it
    ATTACHED = SessionSnapshot("attached", "Chat", "/terminal/cwd", pid=99, attached="22222222")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store, self.alive = StatusStore(self.dir / "status"), {42, 43, 44}
        self.register(42, sessionId=OLD, kind="interactive", status="idle", parkedJobId="22222222")
        self.register(43, sessionId=NEW, kind="bg", jobId="22222222", status="busy", statusUpdatedAt=5000)
        self.register(44, sessionId=BUILD, entrypoint="sdk-cli")

    def tearDown(self):
        self.tmp.cleanup()

    def register(self, pid, **entry):
        (self.dir / f"{pid}.json").write_text(json.dumps(entry))

    def details(self, snapshot):
        registry = ClaudeRegistry(self.dir, alive=lambda pid: pid in self.alive)
        return DetailsLookup(self.store, FollowingRegistry(registry), FakeSeen(10**12)).details_for(snapshot)

    def ids(self, snapshot):
        return [row["id"] for row in self.details(snapshot).agents]

    def file(self, folder, name, started, **record):
        self.store.child(folder).write(name, dict(record, type="shell", started=started))

    def work_before_and_after_the_move(self):
        """Filed as the hooks file it: a tab's shells under the tab and the id, a background one's under its id."""
        old = str(write_transcript(self.dir, OLD, [end_notice("ended")]))
        write_transcript(self.dir, NEW, [end_notice("ended-since")])  # after the move, only the new one is told
        for folder in ("tab", OLD):
            self.file(folder, "before", 1.0, transcript=old)
            self.file(folder, "ended", 1.5, transcript=old)
            self.file(folder, "ended-since", 1.7, transcript=old)
        self.file(NEW, "after", 3.0)
        for build, started in ((BUILD, 2.0), (GONE, 2.5)):  # only BUILD's process still runs
            self.store.child("builds").child(OLD).write(build, {"type": "build", "started": started})

    def test_the_tab_it_was_moved_from_reads_as_the_conversation_that_went_on(self):
        result = self.details(self.TAB)
        self.assertEqual((result.conversation_id, result.status, result.since), (NEW, "working", 5.0))

    def test_without_a_registry_status_it_takes_the_new_conversations_record_never_the_tabs(self):
        self.register(43, sessionId=NEW, kind="bg", jobId="22222222")
        self.store.write("tab", {"status": "idle"})
        self.store.write(NEW, {"status": "waiting"})
        self.assertEqual(self.details(self.TAB).status, "waiting")

    def test_work_running_at_the_move_stays_on_the_one_row_each_once_and_oldest_first(self):
        self.work_before_and_after_the_move()
        for snapshot in (self.TAB, self.ROW):
            self.assertEqual(self.ids(snapshot), ["before", BUILD, "after"])
        left = [*self.store.child("tab").records(), *self.store.child(OLD).records()]
        self.assertEqual(sorted(left), ["before", "before"])

    def test_once_the_tab_it_left_is_closed_only_its_own_work_is_listed_wherever_it_shows(self):
        self.work_before_and_after_the_move()
        self.alive.discard(42)
        self.assertEqual((self.ids(self.ROW), self.ids(self.ATTACHED)), (["after"], ["after"]))

    def test_the_move_stops_subagents_unreported_so_only_the_shown_conversations_own_are_listed(self):
        for folder, agent in (("tab", "in-the-split"), (OLD, "in-the-parked"), (NEW, "its-own")):
            self.store.child(folder).write(agent, {"type": "general-purpose", "started": 1.0})
        self.file(OLD, "shell", 2.0)
        for snapshot in (self.TAB, self.ROW):
            self.assertEqual(self.ids(snapshot), ["its-own", "shell"])

    def test_only_a_row_that_shows_a_background_conversation_looks_for_the_tabs_it_left(self):
        # F-FBC-CR-003: any other row would list the whole registry for nothing
        self.register(42, sessionId=OLD, kind="interactive", status="idle")
        with mock.patch.object(FollowingRegistry, "left_behind", return_value=[]) as looked:
            self.details(self.TAB)
            self.assertEqual(looked.call_count, 0)
            self.details(self.ROW)
        self.assertEqual(looked.call_count, 1)

    def test_with_nothing_parked_a_tab_lists_only_what_was_filed_under_it(self):
        self.register(42, sessionId=OLD, kind="interactive", status="idle")
        self.file(OLD, "carried-over-a-clear", 1.0)
        self.assertEqual(self.ids(self.TAB), [])


if __name__ == "__main__":
    unittest.main()
