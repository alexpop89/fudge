import unittest

from claude_projects.open_conversations import OpenConversations
from tests.support import FakeRegistry

SID = "38185197-ecb0-41dd-9ec7-1703134e950f"


class OpenConversationsTest(unittest.TestCase):
    def setUp(self):
        self.tabs, self.registry = {"T1"}, FakeRegistry()
        self.open = OpenConversations(self.registry, lambda tab: tab in self.tabs)

    def test_claude_registered_sessions_are_open(self):
        self.registry.live = {SID}
        self.assertEqual(self.open.live_session_ids(), {SID})

    def test_a_launched_conversation_is_open_while_its_tab_is(self):
        self.open.remember(SID, "T1")
        self.assertEqual(self.open.live_session_ids(), {SID})

    def test_closing_the_tab_frees_the_conversation_at_once(self):
        self.open.remember(SID, "T1")
        self.tabs.clear()
        self.assertEqual(self.open.live_session_ids(), set())

    def test_once_claude_registers_it_the_registry_decides(self):
        self.open.remember(SID, "T1")
        self.registry.live = {SID}
        self.open.live_session_ids()
        self.registry.live = set()  # /exit in the tab: Claude is gone, the shell tab stays open
        self.assertEqual(self.open.live_session_ids(), set())


if __name__ == "__main__":
    unittest.main()
