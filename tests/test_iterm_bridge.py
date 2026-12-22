"""Against a real panel server on localhost with fake actions behind it: what the Claude Code pane's clicks ask of iTerm2."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.iterm_bridge import NOT_RUNNING, ClaudeFiles, cli_focus, focus_session, open_conversation
from claude_projects.panel_address import PanelAddress
from claude_projects.server import PanelServer, Routes
from tests.support import cli_user, write_transcript

CLAUDE_ID = "38185197-ecb0-41dd-9ec7-1703134e950f"
CONVERSATION = "11111111-1111-4111-8111-111111111111"


class BridgeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.address = PanelAddress(base / "panel-address.json")
        self.files = ClaudeFiles(base / "sessions", base / "projects")
        self.files.registry.mkdir()
        self.focused, self.resumed, self.resume_answer = [], [], {"ok": True}
        self.rows = [{"id": "GUID-1", "conversation": CLAUDE_ID, "status": "idle"}]

        async def nothing(*_):
            return {}

        async def state():
            return {"projects": [{"sessions": self.rows}]}

        routes = Routes({}, state, self.focus, nothing, nothing, self.resume, nothing)
        self.server = PanelServer(routes, token="bridgetest0000000000000")
        self.address.save(await self.server.start())

    async def asyncTearDown(self):
        await self.server.close()
        self.tmp.cleanup()

    async def focus(self, session_id):
        self.focused.append(session_id)
        return session_id in ("GUID-1", "GUID-OWN")

    async def resume(self, session_id):
        self.resumed.append(session_id)
        return self.resume_answer

    async def call(self, function, *args):
        import asyncio
        return await asyncio.to_thread(function, *args)

    async def click(self):
        return await self.call(focus_session, CLAUDE_ID, self.address, self.files)

    async def test_switches_to_the_iterm_tab_holding_a_claude_conversation(self):
        self.assertEqual(await self.click(), "")
        self.assertEqual(self.focused, ["GUID-1"])

    async def test_says_why_it_cannot_switch(self):
        self.rows = [{"id": "GUID-2", "conversation": "other", "status": "idle"}]
        self.assertIn("isn't running in iTerm2", await self.click())
        self.rows = [{"id": "GUID-gone", "conversation": CLAUDE_ID, "status": "idle"}]
        self.assertEqual(await self.click(), "That session is no longer open.")

    def move_to_the_background(self):
        """CONVERSATION was moved as CLAUDE_ID, whose process this test's own stands for."""
        moved = {"type": "continued-in", "sessionId": CONVERSATION, "continuedInSessionId": CLAUDE_ID}
        write_transcript(self.files.projects, CONVERSATION, [cli_user("p"), moved])
        entry = {"sessionId": CLAUDE_ID, "kind": "bg", "jobId": "38185197"}
        (self.files.registry / f"{os.getpid()}.json").write_text(json.dumps(entry))

    async def test_a_background_conversation_switches_to_its_own_tab_else_the_one_it_was_moved_from(self):
        self.move_to_the_background()
        self.rows = [{"id": "GUID-1", "conversation": CONVERSATION, "status": "idle"}]
        self.assertEqual(await self.click(), "")
        self.rows.append({"id": "GUID-OWN", "conversation": CLAUDE_ID, "status": "idle"})
        await self.click()
        self.assertEqual((self.focused, self.resumed), (["GUID-1", "GUID-OWN"], []))

    async def test_a_background_conversation_with_no_tab_is_opened_in_one_or_left_to_the_caller(self):
        self.move_to_the_background()
        self.rows = []
        self.assertEqual(await self.click(), "")
        self.assertEqual(self.resumed, [CLAUDE_ID])
        await self.server.close()
        self.assertIsNone(await self.click())
        with mock.patch("claude_projects.iterm_bridge.focus_session", return_value=None):
            self.assertEqual(cli_focus(CLAUDE_ID), 2)  # the pane then copies the command

    async def test_opens_a_closed_conversation_in_a_new_iterm_tab_or_says_why_not(self):
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "")
        self.assertEqual(self.resumed, [CONVERSATION])
        self.resume_answer = {"ok": False, "error": "That conversation is already open."}
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "That conversation is already open.")

    async def test_without_a_running_iterm_panel_both_say_so(self):
        await self.server.close()
        self.assertEqual(await self.click(), NOT_RUNNING)
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), NOT_RUNNING)


if __name__ == "__main__":
    unittest.main()
