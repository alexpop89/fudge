"""Against a real panel server on localhost with fake actions behind it: what the Claude Code pane's clicks ask of iTerm2."""
import tempfile
import unittest
from pathlib import Path

from claude_projects.iterm_bridge import NOT_RUNNING, focus_session, open_conversation
from claude_projects.panel_address import PanelAddress
from claude_projects.server import PanelServer, Routes

CLAUDE_ID = "38185197-ecb0-41dd-9ec7-1703134e950f"
CONVERSATION = "11111111-1111-4111-8111-111111111111"


class BridgeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.address = PanelAddress(base / "panel-address.json")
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
        return session_id == "GUID-1"

    async def resume(self, session_id):
        self.resumed.append(session_id)
        return self.resume_answer

    async def call(self, function, *args):
        import asyncio
        return await asyncio.to_thread(function, *args)

    async def test_switches_to_the_iterm_tab_holding_a_claude_conversation(self):
        self.assertEqual(await self.call(focus_session, CLAUDE_ID, self.address), "")
        self.assertEqual(self.focused, ["GUID-1"])

    async def test_says_why_it_cannot_switch(self):
        self.rows = [{"id": "GUID-2", "conversation": "other", "status": "idle"}]
        self.assertIn("isn't running in iTerm2", await self.call(focus_session, CLAUDE_ID, self.address))
        self.rows = [{"id": "GUID-gone", "conversation": CLAUDE_ID, "status": "idle"}]
        self.assertEqual(await self.call(focus_session, CLAUDE_ID, self.address), "That session is no longer open.")

    async def test_opens_a_closed_conversation_in_a_new_iterm_tab_or_says_why_not(self):
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "")
        self.assertEqual(self.resumed, [CONVERSATION])
        self.resume_answer = {"ok": False, "error": "That conversation is already open."}
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "That conversation is already open.")

    async def test_without_a_running_iterm_panel_both_say_so(self):
        await self.server.close()
        self.assertEqual(await self.call(focus_session, CLAUDE_ID, self.address), NOT_RUNNING)
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), NOT_RUNNING)


if __name__ == "__main__":
    unittest.main()

