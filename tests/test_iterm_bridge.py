"""Against the iTerm2 script's real server on localhost with fake actions behind it: what the Claude Code pane's clicks ask of iTerm2."""
import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from claude_projects.iterm_bridge import NOT_RUNNING, cli_focus, focus_session, open_conversation
from claude_projects.panel_address import PanelAddress
from claude_projects.server import PanelServer, Routes

CLAUDE_ID = "38185197-ecb0-41dd-9ec7-1703134e950f"
CONVERSATION = "11111111-1111-4111-8111-111111111111"


class BridgeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.address = PanelAddress(base / "panel-address.json")
        self.registry = base / "sessions"
        self.registry.mkdir()
        self.focused, self.resumed, self.resume_answer, self.delay = [], [], {"ok": True}, 0
        self.rows = [{"id": "GUID-1", "conversation": CLAUDE_ID, "status": "idle"}]

        async def state():
            return {"projects": [{"sessions": self.rows}]}

        self.server = PanelServer(Routes(state, self.focus, self.resume), token="bridgetest0000000000000")
        self.url = await self.server.start()
        self.address.save(self.url)
        self.starts, self.comes_up = [], False
        # No click here may start the real script: a stopped one gets this stand-in.
        patched = mock.patch("claude_projects.iterm_bridge.start_iterm_script", self.start)
        patched.start()
        self.addCleanup(patched.stop)

    async def asyncTearDown(self):
        await self.server.close()
        self.tmp.cleanup()

    async def focus(self, session_id):
        self.focused.append(session_id)
        return session_id == "GUID-1"

    async def resume(self, session_id):
        self.resumed.append(session_id)
        await asyncio.sleep(self.delay)
        return self.resume_answer

    def start(self, address):
        """Stands in for starting the script: one that comes up saves where it listens."""
        self.starts.append(address)
        if self.comes_up:
            address.save(self.url)
        return self.comes_up

    def stop_script(self):
        """Nothing listens for a click until a start brings the server up."""
        Path(self.tmp.name, "panel-address.json").unlink()
        self.comes_up = True

    async def call(self, function, *args):
        return await asyncio.to_thread(function, *args)

    async def click(self):
        return await self.call(focus_session, CLAUDE_ID, self.address, self.registry)

    async def test_switches_to_the_iterm_tab_holding_a_claude_conversation(self):
        self.assertEqual(await self.click(), "")
        self.assertEqual((self.focused, self.starts), (["GUID-1"], []))

    async def test_a_click_starts_a_stopped_script_once_and_then_switches(self):
        self.stop_script()
        self.assertEqual(await self.click(), "")
        self.assertEqual((self.starts, self.focused), ([self.address], ["GUID-1"]))

    async def test_opening_starts_a_stopped_script_once_and_then_opens(self):
        self.stop_script()
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "")
        self.assertEqual((self.starts, self.resumed), ([self.address], [CONVERSATION]))

    async def test_a_script_too_slow_to_answer_is_neither_started_nor_asked_twice(self):
        self.delay = 0.3
        with mock.patch("claude_projects.iterm_bridge._TIMEOUT", 0.1):
            self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), NOT_RUNNING)
        self.assertEqual((self.starts, self.resumed), ([], [CONVERSATION]))
        await asyncio.sleep(self.delay)  # the server's late answer goes out before it is closed

    async def test_says_why_it_cannot_switch(self):
        self.rows = [{"id": "GUID-2", "conversation": "other", "status": "idle"}]
        self.assertIn("isn't running in iTerm2", await self.click())
        self.rows = [{"id": "GUID-gone", "conversation": CLAUDE_ID, "status": "idle"}]
        self.assertEqual(await self.click(), "That session is no longer open.")

    def run_in_the_background(self):
        """The background service runs CLAUDE_ID, in a process this test's own stands for."""
        entry = {"sessionId": CLAUDE_ID, "kind": "bg", "jobId": "38185197"}
        (self.registry / f"{os.getpid()}.json").write_text(json.dumps(entry))

    async def test_a_background_conversation_with_no_tab_is_opened_in_one_or_left_to_the_caller(self):
        self.run_in_the_background()
        self.rows = []
        self.assertEqual(await self.click(), "")
        self.assertEqual(self.resumed, [CLAUDE_ID])
        await self.server.close()
        self.assertIsNone(await self.click())
        self.assertEqual(len(self.starts), 1)  # the branch that would open a tab asks for no second start
        with mock.patch("claude_projects.iterm_bridge.focus_session", return_value=None):
            self.assertEqual(cli_focus(CLAUDE_ID), 2)  # the pane then copies the command

    async def test_opens_a_closed_conversation_in_a_new_iterm_tab_or_says_why_not(self):
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "")
        self.assertEqual(self.resumed, [CONVERSATION])
        self.resume_answer = {"ok": False, "error": "That conversation is already open."}
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), "That conversation is already open.")

    async def test_with_a_script_that_cannot_be_started_both_say_so_after_one_try_each(self):
        await self.server.close()
        self.assertEqual(await self.click(), NOT_RUNNING)
        self.assertEqual(len(self.starts), 1)
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), NOT_RUNNING)
        self.assertEqual(len(self.starts), 2)

    async def test_another_program_on_the_saved_port_that_does_not_speak_http_counts_as_no_script(self):
        await self.server.close()

        async def garbage(reader, writer):
            if await reader.read(65536):  # the look for a listener sends nothing
                writer.write(b"not http at all\r\n\r\n")
            writer.close()

        other = await asyncio.start_server(garbage, "127.0.0.1", 0)
        self.address.save(f"http://127.0.0.1:{other.sockets[0].getsockname()[1]}/bridgetest0000000000000")
        self.assertEqual(await self.click(), NOT_RUNNING)
        self.assertEqual(await self.call(open_conversation, CONVERSATION, self.address), NOT_RUNNING)
        other.close()
        await other.wait_closed()


if __name__ == "__main__":
    unittest.main()
