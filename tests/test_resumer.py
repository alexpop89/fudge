import tempfile
import unittest

from claude_projects.iterm_launcher import LaunchFailed
from claude_projects.open_conversations import OpenConversations
from claude_projects.resumer import Resumer
from claude_projects.transcripts import Conversation
from tests.support import FakeLauncher, FakeRegistry

SID = "38185197-ecb0-41dd-9ec7-1703134e950f"


class FakeIndex:
    def __init__(self, conversation=None):
        self.conversation, self.asked = conversation, []

    def find(self, session_id):
        self.asked.append(session_id)
        return (self.conversation, 1.0) if self.conversation and self.conversation.session_id == session_id else None


class ResumerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conversation = Conversation(SID, self.tmp.name, "title", "prompt")

    def tearDown(self):
        self.tmp.cleanup()

    def resumer(self, conversation="default", live=(), error=None, tab_open=lambda _tab: False, jobs=None):
        index = FakeIndex(self.conversation if conversation == "default" else conversation)
        self.launcher = FakeLauncher(error)
        return Resumer(index, OpenConversations(FakeRegistry(live=live, jobs=jobs), tab_open), self.launcher)

    async def test_a_background_conversation_gets_a_tab_attached_to_it_never_a_second_copy(self):
        resumer = self.resumer(live={SID}, jobs={SID: "38185197"})
        self.assertEqual(await resumer.resume(SID), {"ok": True})
        self.assertEqual((self.launcher.attached, self.launcher.opened), (["38185197"], []))
        self.launcher.error = LaunchFailed("no window")
        self.assertEqual(await resumer.resume(SID), {"ok": False, "error": "Couldn't open a new iTerm2 tab."})

    async def test_unknown_id_is_none(self):
        self.assertIsNone(await self.resumer(conversation=None).resume(SID))
        self.assertEqual(self.launcher.opened, [])

    async def test_a_live_conversation_is_refused(self):
        result = await self.resumer(live={SID}).resume(SID)
        self.assertEqual(result, {"ok": False, "error": "That conversation is already open."})
        self.assertEqual(self.launcher.opened, [])

    async def test_a_missing_folder_is_refused(self):
        missing = Conversation(SID, self.tmp.name + "/gone", "t", "p")
        result = await self.resumer(conversation=missing).resume(SID)
        self.assertEqual(result, {"ok": False, "error": "That conversation's folder no longer exists."})
        self.assertEqual(self.launcher.opened, [])

    async def test_a_file_in_place_of_the_folder_is_refused(self):
        path = self.tmp.name + "/file"
        open(path, "w").close()
        result = await self.resumer(conversation=Conversation(SID, path, "t", "p")).resume(SID)
        self.assertFalse(result["ok"])
        self.assertEqual(self.launcher.opened, [])

    async def test_a_failed_launch_is_refused(self):
        result = await self.resumer(error=LaunchFailed("no window")).resume(SID)
        self.assertEqual(result, {"ok": False, "error": "Couldn't open a new iTerm2 tab."})

    async def test_success_hands_the_indexed_folder_to_the_launcher(self):
        resumer = self.resumer()
        self.assertEqual(await resumer.resume(SID), {"ok": True})
        self.assertEqual(self.launcher.opened, [(self.tmp.name, SID)])

    async def test_a_folder_with_control_characters_is_refused(self):
        for char in ("\x03", "\x15", "\r", "\n", "\x1b", "\x7f"):
            folder = f"{self.tmp.name}/a{char}touch ~/x"
            result = await self.resumer(conversation=Conversation(SID, folder, "t", "p")).resume(SID)
            self.assertIn("control characters", result["error"], repr(char))
            self.assertEqual(self.launcher.opened, [])

    async def test_a_second_resume_is_refused_until_its_tab_closes(self):
        tabs = {"T-NEW"}
        resumer = self.resumer(tab_open=lambda tab: tab in tabs)
        await resumer.resume(SID)
        self.assertEqual(await resumer.resume(SID), {"ok": False, "error": "That conversation is already open."})
        tabs.clear()
        self.assertEqual(await resumer.resume(SID), {"ok": True})
        self.assertEqual(len(self.launcher.opened), 2)

    async def test_a_failed_launch_does_not_block_a_retry(self):
        resumer = self.resumer(error=LaunchFailed("no window"))
        await resumer.resume(SID)
        self.launcher.error = None
        self.assertEqual(await resumer.resume(SID), {"ok": True})


if __name__ == "__main__":
    unittest.main()
