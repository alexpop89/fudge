"""Paints the terminal panel onto a screen: the scrolling body above, usage, a message and key hints pinned below.

The screen is anything with size(), clear(), put(y, x, text, style, selected) and show(): curses in the app,
a text grid in tests.
"""
from __future__ import annotations

from typing import List, Sequence

from .tui_model import Line, Span, layout

HINTS = "⏎ open  p pin  / search  q quit"


def draw(screen, body: Sequence[Line], footer: Sequence[Line], selected: str, message: str, scroll: int) -> int:
    """Draws everything and returns the scroll offset that keeps the selected row in view."""
    rows, cols = screen.size()
    bottom = _bottom(footer, message, rows)
    height = max(1, rows - len(bottom))
    scroll = _scroll(body, selected, scroll, height)
    screen.clear()
    for y, line in enumerate(body[scroll:scroll + height]):
        _paint(screen, y, line, cols, bool(line.key) and line.key == selected)
    for offset, line in enumerate(bottom):
        _paint(screen, rows - len(bottom) + offset, line, cols, False)
    screen.show()
    return scroll


def _bottom(footer: Sequence[Line], message: str, rows: int) -> List[Line]:
    tail = [Line((Span(message, "working"),)), Line((Span(HINTS, "muted"),))]
    return list(footer) + tail if rows - len(footer) - len(tail) >= 2 else tail[-1:] if rows >= 3 else []


def _scroll(body: Sequence[Line], selected: str, scroll: int, height: int) -> int:
    index = next((i for i, line in enumerate(body) if line.key and line.key == selected), None)
    if index is None:
        return min(scroll, max(0, len(body) - height))
    return index - height + 1 if index >= scroll + height else min(scroll, index)


def _paint(screen, y: int, line: Line, cols: int, selected: bool) -> None:
    if selected:
        screen.put(y, 0, " " * (cols - 1), "", True)
    for x, text, style in layout(line, cols - 1):  # curses can't write the very last cell of a row
        screen.put(y, x, text, style, selected)
