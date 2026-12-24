import time
import unittest

from claude_projects.tui_text import age, clip, countdown, display_width, when


class TuiTextTest(unittest.TestCase):
    def test_wide_characters_take_two_columns(self):
        self.assertEqual((display_width("abc"), display_width("日本"), display_width("●↳█")), (3, 4, 3))

    def test_clip_fits_the_width_with_an_ellipsis(self):
        self.assertEqual(clip("Fix login redirect", 10), "Fix login…")
        self.assertEqual(clip("short", 10), "short")
        self.assertEqual(clip("日本語のタイトル", 5), "日本…")
        self.assertEqual(clip("anything", 0), "")

    def test_age_like_the_claude_code_pane(self):
        now = 10_000_000.0
        self.assertEqual([age(now - s, now) for s in (5, 300, 7200, 259200)], ["now", "5m", "2h", "3d"])

    def test_countdown_picks_the_two_largest_units(self):
        self.assertEqual([countdown(s) for s in (320_000, 18_000 + 720, 600, -5)], ["3d 16h", "5h 12m", "10m", "0m"])

    def test_when_is_local_weekday_and_time(self):
        stamp = time.mktime((2026, 11, 29, 1, 59, 0, 0, 0, -1))
        self.assertEqual(when(stamp), "Sun 01:59")


if __name__ == "__main__":
    unittest.main()
