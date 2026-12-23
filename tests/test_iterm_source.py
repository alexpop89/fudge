import unittest

from claude_projects.iterm_source import ItermSessionSource, as_pid, clean_name, is_claude, tab_shortcut
from claude_projects.view_model import SessionSnapshot
from tests.support import BrokenSession, FakeApp, FakeSession, FakeTab, FakeWindow, claude_session


class SnapshotsTest(unittest.IsolatedAsyncioTestCase):
    async def test_lists_only_claude_sessions_in_window_and_tab_order(self):
        shell = FakeSession("shell", processTitle="zsh", commandLine="zsh -l", autoName="~", path="/Users/me")
        app = FakeApp(
            FakeWindow(FakeTab(claude_session("a", "✳ wiz fix issues", "/w/byte", pid=9856)),
                       FakeTab(shell, claude_session("b", "Chat", "/p/pawpy"))),
            FakeWindow(FakeTab(claude_session("c", "◐ BE-737 review", "/w/byte", pid=9680))))
        self.assertEqual(await ItermSessionSource(app).snapshots(), [
            SessionSnapshot("a", "wiz fix issues", "/w/byte", "⌘1", 9856),
            SessionSnapshot("b", "Chat", "/p/pawpy", "⌘2", None),
            SessionSnapshot("c", "BE-737 review", "/w/byte", "⌘1", 9680)])

    async def test_a_tab_attached_to_a_background_session_says_which(self):
        session = FakeSession("a", processTitle="claude", commandLine="claude attach 38185197", autoName="Chat")
        snapshots = await ItermSessionSource(FakeApp(FakeWindow(FakeTab(session)))).snapshots()
        self.assertEqual(snapshots, [SessionSnapshot("a", "Chat", "", "⌘1", attached="38185197")])

    async def test_skips_sessions_that_fail_to_report(self):
        app = FakeApp(FakeWindow(FakeTab(BrokenSession("x"), claude_session("a", "Chat", "/r"))))
        self.assertEqual([s.session_id for s in await ItermSessionSource(app).snapshots()], ["a"])

    async def test_falls_back_to_session_name_and_empty_path(self):
        session = FakeSession("a", processTitle="claude", name="✳ fix bug (claude)")
        snapshots = await ItermSessionSource(FakeApp(FakeWindow(FakeTab(session)))).snapshots()
        self.assertEqual(snapshots, [SessionSnapshot("a", "fix bug", "", "⌘1")])

    async def test_no_windows(self):
        self.assertEqual(await ItermSessionSource(FakeApp()).snapshots(), [])


class IsClaudeTest(unittest.TestCase):
    def test_detects_claude(self):
        for values in ({"processTitle": "claude"}, {"processTitle": "node", "commandLine": "/Users/me/.local/bin/claude --resume"}):
            with self.subTest(values=values):
                self.assertTrue(is_claude(values))

    def test_rejects_everything_else(self):
        for values in ({}, {"processTitle": "zsh", "commandLine": "zsh -l"}, {"commandLine": "claude-monitor"},
                       {"processTitle": None, "commandLine": None}, {"commandLine": "vim claude"}):
            with self.subTest(values=values):
                self.assertFalse(is_claude(values))


class AsPidTest(unittest.TestCase):
    def test_accepts_positive_ints_and_digit_strings(self):
        self.assertEqual([as_pid(9856), as_pid("9856")], [9856, 9856])

    def test_rejects_everything_else(self):
        for value in (None, 0, -1, True, False, "abc", "", "-5", 9.5, "9.5"):
            with self.subTest(value=value):
                self.assertIsNone(as_pid(value))


class NamingTest(unittest.TestCase):
    def test_clean_name(self):
        cases = {"✳ wiz fix issues": "wiz fix issues", "◐ grouping (claude)": "grouping", "Chat (claude)": "Chat",
                 "#12 fix": "#12 fix", "  ": "Claude", "": "Claude", "✳ ": "Claude"}
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(clean_name(raw), expected)

    def test_tab_shortcut_covers_command_1_to_9(self):
        self.assertEqual([tab_shortcut(i) for i in (0, 8, 9)], ["⌘1", "⌘9", ""])


if __name__ == "__main__":
    unittest.main()
