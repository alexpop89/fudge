import asyncio
import tempfile
import unittest

from claude_projects.iterm_launcher import LaunchFailed
from claude_projects.open_conversations import OpenConversations
from claude_projects.resumer import Resumer
from claude_projects.transcripts import Conversation
from tests.support import SID, FakeLauncher, FakeRegistry

OTHER_SID = "6d3b7f0e-9a41-4c2e-8f55-0b1c2d3e4f5a"
WAIT = 5  # seconds; only a failing test ever waits this long


class FakeIndex:
    def __init__(self, conversation=None, *others):
        self.conversations = {found.session_id: found for found in (conversation, *others) if found}
        self.asked = []

    def find(self, session_id):
        self.asked.append(session_id)
        return (self.conversations[session_id], 1.0) if session_id in self.conversations else None


class ResumerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.conversation = Conversation(SID, self.tmp.name, "title", "prompt")

    def tearDown(self):
        self.tmp.cleanup()

    def resumer(self, conversation="default", live=(), error=None, tab_open=lambda _tab: False, jobs=None, others=()):
        index = FakeIndex(self.conversation if conversation == "default" else conversation, *others)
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

    async def test_two_resumes_at_once_open_one_tab_and_refuse_the_second(self):
        resumer = self.resumer(tab_open=lambda tab: tab == "T-NEW")
        open_tab = self.launcher.open

        async def slow_open(cwd, session_id):
            await asyncio.sleep(0.05)  # a real tab takes a moment, long enough for the other call to check
            return await open_tab(cwd, session_id)

        self.launcher.open = slow_open
        results = await asyncio.gather(resumer.resume(SID), resumer.resume(SID))
        self.assertCountEqual(results, [{"ok": True}, {"ok": False, "error": "That conversation is already open."}])
        self.assertEqual(self.launcher.opened, [(self.tmp.name, SID)])

    async def test_an_open_that_never_finishes_does_not_hold_back_another_conversation(self):
        resumer = self.resumer(others=(Conversation(OTHER_SID, self.tmp.name, "t", "p"),))
        open_tab, started, release = self.launcher.open, asyncio.Event(), asyncio.Event()

        async def stuck_open(cwd, session_id):
            if session_id == SID:
                started.set()
                await release.wait()
            return await open_tab(cwd, session_id)

        self.launcher.open = stuck_open
        stuck = asyncio.create_task(resumer.resume(SID))
        await asyncio.wait_for(started.wait(), WAIT)
        try:
            self.assertEqual(await asyncio.wait_for(resumer.resume(OTHER_SID), WAIT), {"ok": True})
        finally:
            release.set()
            await stuck

    async def test_a_failed_launch_does_not_block_a_retry(self):
        resumer = self.resumer(error=LaunchFailed("no window"))
        await resumer.resume(SID)
        self.launcher.error = None
        self.assertEqual(await resumer.resume(SID), {"ok": True})


if __name__ == "__main__":
    unittest.main()
