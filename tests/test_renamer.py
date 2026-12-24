import unittest

from claude_projects.renamer import MAX_TITLE, RenameRefused, clean_title, input_box_is_empty
from tests.support import IDLE_SCREEN, RULE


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


if __name__ == "__main__":
    unittest.main()
