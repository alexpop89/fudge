"""Fudge in any terminal: `fudge` draws the panel in the pane it runs in. Curses lives here and only here.

It restarts itself onto new code once an update lands, and quitting it never waits for the update check.
"""
from __future__ import annotations

import contextlib
import curses
import locale
import logging
import os
import select
import signal
import sys
import threading
from typing import Optional, Sequence

from .desktop import copy, iterm_script_running, notify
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
_DIM = ("muted", "background", "idle", "unknown", "closed")
_FALLBACK_LOCALE = "C.UTF-8"  # draws every character and needs no language installed


class Effects:
    copy, notify, iterm_script_running = staticmethod(copy), staticmethod(notify), staticmethod(iterm_script_running)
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
        elif _terminal_gone():
            os._exit(0)  # not a return: curses fails putting back a gone terminal, and Python's exit then waits for git
    return app.running  # F-BRAC-004: a quit in the same poll as the update wins


def _terminal_gone() -> bool:
    """Whether the terminal was closed or taken away: curses then fails at once instead of after the poll."""
    terminal, poller = sys.stdout.fileno(), select.poll()
    poller.register(terminal, select.POLLIN)
    # macOS answers POLLNVAL for a live /dev/tty too, so it counts only once the terminal is no terminal any more
    lost = select.POLLHUP | select.POLLERR | (0 if os.isatty(terminal) else select.POLLNVAL)
    return any(event & lost for _, event in poller.poll(0))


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


def _set_locale() -> None:
    """So curses draws ●, ↳ and █ as themselves, also where the terminal's language isn't installed."""
    for category, name in ((locale.LC_ALL, ""), (locale.LC_CTYPE, _FALLBACK_LOCALE)):
        with contextlib.suppress(locale.Error):  # not installed here
            locale.setlocale(category, name)
            return


def main() -> None:
    _set_locale()
    os.environ.setdefault("ESCDELAY", "25")  # Esc closes the search right away, not after a second
    logging.getLogger().addHandler(logging.NullHandler())  # with no handler, a failed check prints over the screen
    try:
        signal.signal(signal.SIGINT, signal.default_int_handler)  # the `fudge` script's handler only covers its start
        if curses.wrapper(run, watch_for_updates()):
            os.execv(sys.executable, [sys.executable, *sys.argv])  # same pane, same pid, new code
    except KeyboardInterrupt:
        with contextlib.suppress(curses.error):  # curses may not have started
            if not curses.isendwin():  # wrapper ended it on a plain Ctrl-C; ending twice repeats the closing sequence
                curses.endwin()  # Ctrl-C while it opens the screen would leave the shell without echo
        os._exit(130)  # F-BRAC-011: no traceback, no wait on git. F-BRAC-CR-004: Ctrl-C's usual status, 128 + SIGINT
    os._exit(0)  # F-BRAC-003: shutting Python down would wait for a git call the update check still has running
