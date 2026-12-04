import unittest

from claude_projects.session_details import Details, DetailsLookup
from claude_projects.view_model import SessionSnapshot
from tests.support import FakeRegistry, FakeStore

SNAPSHOT = SessionSnapshot("s1", "Chat", "/terminal/cwd", "⌘1", pid=42)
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

    def test_knows_which_conversation_the_session_holds(self):
        self.assertEqual(details(dict(USER_ENTRY, sessionId="c-registry"), {"claude_session_id": "c-hook"}).conversation_id, "c-registry")
        self.assertEqual(details(None, {"status": "idle", "claude_session_id": "c-hook"}).conversation_id, "c-hook")
        self.assertEqual(details().conversation_id, "")

    def test_lists_the_sessions_running_subagents(self):
        agents = {"a1": {"type": "Explore", "started": 100.0}}
        self.assertEqual([agent["id"] for agent in details(agents=agents).agents], ["a1"])


if __name__ == "__main__":
    unittest.main()
