import unittest

from claude_projects.tui_draw import HINTS, draw
from claude_projects.tui_model import Line, Span
from claude_projects.tui_text import clip


class TextCanvas:
    """A screen made of text, so tests can read what curses would show."""

    def __init__(self, rows, cols):
        self.rows, self.cols = rows, cols
        self.grid, self.selected = [[" "] * cols for _ in range(rows)], set()

    def size(self):
        return self.rows, self.cols

    def clear(self):
        self.grid, self.selected = [[" "] * self.cols for _ in range(self.rows)], set()

    def put(self, y, x, text, style, selected):
        self.grid[y][x:x + len(text)] = list(text)[: self.cols - x]
        if selected:
            self.selected.add(y)

    def show(self):
        pass

    def text(self):
        return ["".join(row).rstrip() for row in self.grid]


def rows(count):
    return [Line((Span(f"row {i}"),), key=f"s:{i}") for i in range(count)]


class DrawTest(unittest.TestCase):
    def test_footer_message_and_hints_stay_at_the_bottom(self):
        canvas = TextCanvas(8, 30)
        footer = [Line((Span("Usage"),))]
        draw(canvas, rows(2), footer, selected="s:1", message="Copied", scroll=0)
        self.assertEqual(canvas.text(), ["row 0", "row 1", "", "", "", "Usage", "Copied", clip(HINTS, 29)])
        self.assertEqual(canvas.selected, {1})

    def test_scrolls_to_keep_the_selection_in_view(self):
        canvas = TextCanvas(5, 30)
        scroll = draw(canvas, rows(10), [], selected="s:7", message="", scroll=0)
        self.assertEqual(canvas.text()[:3], ["row 5", "row 6", "row 7"])
        self.assertEqual(scroll, 5)
        self.assertEqual(draw(canvas, rows(10), [], selected="s:2", message="", scroll=scroll), 2)

    def test_a_pane_too_short_for_the_footer_drops_it(self):
        canvas = TextCanvas(4, 30)
        draw(canvas, rows(2), [Line((Span("Usage"),))] * 3, selected="", message="", scroll=0)
        self.assertEqual(canvas.text()[:2], ["row 0", "row 1"])
        self.assertNotIn("Usage", canvas.text())


if __name__ == "__main__":
    unittest.main()
