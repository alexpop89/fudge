import unittest

from claude_projects.iterm_terminal import ItermTerminal, SessionGone
from tests.support import FakeApp, FakeTab, FakeWindow, claude_session


class ItermTerminalTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.session = claude_session("a", "Chat", "/r", pid=77)
        self.session.screen = ["first", "❯"]
        self.terminal = ItermTerminal(FakeApp(FakeWindow(FakeTab(self.session))))

    async def test_focus_activates_tab_and_window(self):
        self.assertTrue(await self.terminal.focus("a"))
        self.assertEqual(self.session.activations, [(True, True)])

    async def test_focus_unknown_session(self):
        self.assertFalse(await self.terminal.focus("gone"))

    async def test_pid_of(self):
        self.assertEqual(await self.terminal.pid_of("a"), 77)
        self.session.variables["jobPid"] = "not a pid"
        self.assertIsNone(await self.terminal.pid_of("a"))

    async def test_screen_lines(self):
        self.assertEqual(await self.terminal.screen_lines("a"), ["first", "❯"])

    async def test_send_text_never_broadcasts(self):
        await self.terminal.send_text("a", "/rename x\r")
        self.assertEqual(self.session.sent, [("/rename x\r", True)])

    async def test_closed_session_raises_session_gone(self):
        for call in (self.terminal.pid_of("gone"), self.terminal.screen_lines("gone"), self.terminal.send_text("gone", "x")):
            with self.subTest(call=call.__qualname__):
                with self.assertRaises(SessionGone):
                    await call


if __name__ == "__main__":
    unittest.main()
