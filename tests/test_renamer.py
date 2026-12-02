import asyncio
import unittest

from claude_projects.iterm_terminal import SessionGone
from claude_projects.renamer import MAX_TITLE, RenameRefused, SessionRenamer, Timing, clean_title, input_box_is_empty
from tests.support import IDLE_SCREEN, RULE, FakeRegistry

IDLE_ENTRY = {"status": "idle", "name": "byte-d5", "nameSource": "derived"}
FAST = Timing(confirm_timeout=0.3, poll_interval=0.01)


class FakeTerminal:
    def __init__(self, screen=IDLE_SCREEN, on_send=None, gone=False):
        self.screen, self.on_send, self.gone = list(screen), on_send, gone
        self.sent, self.calls = [], []

    async def pid_of(self, session_id):
        self.calls.append("pid_of")
        if self.gone:
            raise SessionGone(session_id)
        return 42

    async def screen_lines(self, session_id):
        return list(self.screen)

    async def send_text(self, session_id, text):
        self.sent.append(text)
        if self.on_send:
            self.on_send(text)


class CleanTitleTest(unittest.TestCase):
    def test_trims_and_collapses_whitespace(self):
        self.assertEqual(clean_title("  pawpy   sleep\tfix  "), "pawpy sleep fix")

    def test_control_characters_cannot_add_keystrokes(self):
        for raw, expected in (("fix\r\n/exit", "fix /exit"), ("a\x1b[Bb", "a [Bb"), ("x y", "x y")):
            with self.subTest(raw=raw):
                self.assertEqual(clean_title(raw), expected)

    def test_truncates_long_names(self):
        self.assertEqual(len(clean_title("n" * 200)), MAX_TITLE)

    def test_empty_names_are_refused(self):
        for raw in ("", "   ", "\r\n\x1b", None):
            with self.subTest(raw=raw):
                self.assertRaises(RenameRefused, clean_title, raw)


class InputBoxTest(unittest.TestCase):
    def test_real_idle_screen(self):
        self.assertTrue(input_box_is_empty(IDLE_SCREEN))

    def test_unsafe_screens(self):
        screens = {
            "draft": [RULE, "❯ half written message", RULE],
            "multi-line draft": [RULE, "❯ ", "  second line", RULE],
            "trust dialog": ["Quick safety check", "❯ No, exit", "  Yes, I trust this folder"],
            "permission dialog": ["Do you want to proceed?", "❯ 1. Yes", "  2. No"],
            "no prompt": ["Sautéed for 52s", RULE],
            "bare prompt without rules": ["some output", "❯", "more output"],
            "empty screen": [],
        }
        for label, screen in screens.items():
            with self.subTest(screen=label):
                self.assertFalse(input_box_is_empty(screen))


class SessionRenamerTest(unittest.IsolatedAsyncioTestCase):
    def make(self, entry=IDLE_ENTRY, **terminal_options):
        self.registry = FakeRegistry({42: dict(entry)} if entry else {})
        self.terminal = FakeTerminal(**terminal_options)
        return SessionRenamer(self.terminal, self.registry, FAST)

    def claude_renames(self, delay=0.0):
        def on_send(text):
            name = text[len("/rename "):-1]
            update = lambda: self.registry.entries[42].update(name=name, nameSource="user")  # noqa: E731
            asyncio.get_running_loop().call_later(delay, update)
        return on_send

    async def test_types_rename_and_waits_for_claude_to_confirm(self):
        renamer = self.make(on_send=self.claude_renames(delay=0.05))
        self.assertEqual(await renamer.rename("s1", "  sleep   logging "), "sleep logging")
        self.assertEqual(self.terminal.sent, ["/rename sleep logging\r"])

    async def test_refuses_unless_claude_is_idle(self):
        cases = {"busy": "busy", "waiting": "waiting for your answer", "compacting": "Couldn't confirm"}
        for status, message in cases.items():
            with self.subTest(status=status):
                renamer = self.make(dict(IDLE_ENTRY, status=status))
                with self.assertRaisesRegex(RenameRefused, message):
                    await renamer.rename("s1", "new")
                self.assertEqual(self.terminal.sent, [])

    async def test_refuses_when_the_session_is_not_running_claude(self):
        renamer = self.make(entry=None)
        with self.assertRaisesRegex(RenameRefused, "isn't running Claude"):
            await renamer.rename("s1", "new")
        self.assertEqual(self.terminal.sent, [])

    async def test_refuses_when_the_input_box_has_text(self):
        renamer = self.make(screen=[RULE, "❯ don't clobber me", RULE])
        with self.assertRaisesRegex(RenameRefused, "unsent text"):
            await renamer.rename("s1", "new")
        self.assertEqual(self.terminal.sent, [])

    async def test_refuses_closed_session(self):
        with self.assertRaisesRegex(RenameRefused, "closed"):
            await self.make(gone=True).rename("s1", "new")

    async def test_empty_name_never_touches_the_terminal(self):
        renamer = self.make()
        with self.assertRaisesRegex(RenameRefused, "empty"):
            await renamer.rename("s1", " \n ")
        self.assertEqual((self.terminal.calls, self.terminal.sent), ([], []))

    async def test_reports_when_claude_never_confirms(self):
        renamer = self.make()
        with self.assertRaisesRegex(RenameRefused, "didn't confirm"):
            await renamer.rename("s1", "new")
        self.assertEqual(self.terminal.sent, ["/rename new\r"])


if __name__ == "__main__":
    unittest.main()
