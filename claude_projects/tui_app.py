"""Fudge in any terminal: `fudge` draws the panel in the pane it runs in. Curses lives here and only here.

It restarts itself onto new code once an update lands, and quitting it never waits for the update check.
"""
from __future__ import annotations

import curses
import locale
import logging
import os
import sys
import threading
from typing import Optional, Sequence

from .desktop import copy, iterm_panel_running, notify
from .iterm_bridge import NOT_RUNNING, focus_session, open_conversation
from .local_core import LocalCore
from .self_update import watch_for_updates
from .tui_controller import Controller
from .tui_draw import draw
from .tui_model import Line

_POLL_MS = 250
_KEYS = {curses.KEY_UP: "up", curses.KEY_DOWN: "down", curses.KEY_ENTER: "enter", curses.KEY_BACKSPACE: "backspace",
         "\n": "enter", "\r": "enter", "\x1b": "escape", "\x7f": "backspace", "\b": "backspace"}
_COLORS = {"waiting": curses.COLOR_RED, "done": curses.COLOR_GREEN, "working": curses.COLOR_YELLOW}
_DIM = ("muted", "idle", "unknown", "closed")


class Effects:
    copy, notify, iterm_panel_running = staticmethod(copy), staticmethod(notify), staticmethod(iterm_panel_running)
    focus = staticmethod(focus_session)

    @staticmethod
    def open(conversation_id: str) -> Optional[str]:
        problem = open_conversation(conversation_id)
        return None if problem == NOT_RUNNING else problem


class CursesScreen:
    def __init__(self, window):
        self._window, self._attrs = window, _attributes()

    def size(self):
        return self._window.getmaxyx()

    def clear(self) -> None:
        self._window.erase()

    def put(self, y: int, x: int, text: str, style: str, selected: bool) -> None:
        attr = sum(self._attrs.get(word, 0) for word in style.split()) | (curses.A_REVERSE if selected else 0)
        try:
            self._window.addstr(y, x, text, attr)
        except curses.error:
            pass  # text running into the window's edge; the layout already keeps it inside

    def show(self) -> None:
        self._window.refresh()


def _attributes() -> dict:
    curses.start_color()
    curses.use_default_colors()
    for number, color in enumerate(_COLORS.values(), start=1):
        curses.init_pair(number, color, -1)
    attrs = {name: curses.color_pair(number) for number, name in enumerate(_COLORS, start=1)}
    return dict(attrs, bold=curses.A_BOLD, **{name: curses.A_DIM for name in _DIM})


def run(window, updated: threading.Event) -> bool:
    """Draws until a quit or an update, and answers whether it stopped for the update."""
    curses.curs_set(0)
    window.timeout(_POLL_MS)
    curses.mousemask(curses.BUTTON1_CLICKED | curses.BUTTON1_DOUBLE_CLICKED)
    app, screen, scroll = Controller(LocalCore(), Effects()), CursesScreen(window), 0
    while app.running and not updated.is_set():
        app.tick()
        body = app.body()
        scroll = draw(screen, body, app.footer(window.getmaxyx()[1] - 1), app.ui.selected, app.message, scroll)
        name = _read(window, body, scroll)
        if name:
            app.key(name)
    return app.running  # F-BRAC-004: a quit in the same poll as the update wins


def _read(window, body: Sequence[Line], scroll: int) -> str:
    try:
        key = window.get_wch()
    except curses.error:
        return ""  # no key within the poll interval
    if key == curses.KEY_MOUSE:
        return _mouse(body, scroll)
    if key in _KEYS:
        return _KEYS[key]
    return f"char:{key}" if isinstance(key, str) and key.isprintable() else ""


def _mouse(body: Sequence[Line], scroll: int) -> str:
    try:
        _, _, y, _, state = curses.getmouse()
    except curses.error:
        return ""
    index = scroll + y
    target = body[index].key if 0 <= index < len(body) else ""
    return f"{'double' if state & curses.BUTTON1_DOUBLE_CLICKED else 'click'}:{target}" if target else ""


def main() -> None:
    locale.setlocale(locale.LC_ALL, "")  # so curses draws ●, ↳ and █ as themselves
    os.environ.setdefault("ESCDELAY", "25")  # Esc closes the search right away, not after a second
    logging.getLogger().addHandler(logging.NullHandler())  # with no handler, a failed check prints over the screen
    if _stopped_for_update():
        os.execv(sys.executable, [sys.executable, *sys.argv])  # same pane, same pid, new code
    os._exit(0)  # F-BRAC-003: shutting Python down would wait for a git call the update check still has running


def _stopped_for_update() -> bool:
    try:
        return curses.wrapper(run, watch_for_updates())
    except KeyboardInterrupt:
        return False  # F-BRAC-011: Ctrl-C quits as q does, so it reaches the same exit
