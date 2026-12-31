"""What the terminal panel does with keys and clicks, and when it refreshes. No curses here: keys arrive as names
such as "up", "enter", "char:p" or "click:<row key>", so all of it is testable."""
from __future__ import annotations

import asyncio
import time
from typing import Callable, List, Optional

from .tui_model import Line, Ui, body_lines, footer_lines, keys_of, move
from .waiting_alerts import WaitingAlerts

REFRESH_SECONDS, HISTORY_SECONDS, MESSAGE_SECONDS = 1.0, 15.0, 6.0
_COMMANDS = {"q": "quit", "p": "pin", "/": "search", "o": "older", "j": "down", "k": "up"}
_LIVE, _RESUMABLE = ("s", "n", "f"), ("c", "o")


class Controller:
    """core: LocalCore (or a fake). effects: copy(text), notify(message), iterm_script_running(), focus(conversation) -> ""
    or why not, open(conversation) -> "" or why not; both answer None when only the iTerm2 script could and there's none."""

    def __init__(self, core, effects, clock: Callable[[], float] = time.time):
        self.ui, self.running, self.message = Ui(), True, ""
        self._core, self._effects, self._clock = core, effects, clock
        self._state, self._history = {"projects": []}, {"conversations": [], "total": 0}
        self._state_at = self._history_at = self._message_at = None
        self._alerts = WaitingAlerts(self._notify)

    def tick(self) -> None:
        now = self._clock()
        if self._state_at is None or now - self._state_at >= REFRESH_SECONDS:
            self._refresh_state()
        if self._history_at is None or now - self._history_at >= HISTORY_SECONDS:
            self._refresh_history()
        if self.message and now - self._message_at >= MESSAGE_SECONDS:
            self.message = ""
        self._settle()

    def body(self) -> List[Line]:
        return body_lines(self._state, self._history, self.ui, self._clock())

    def footer(self, width: int) -> List[Line]:
        return footer_lines(self._state.get("usage"), width, self._clock())

    def key(self, name: str) -> None:
        if not (self.ui.searching and self._typed(name)):
            name = _COMMANDS.get(name[5:], "") if name.startswith("char:") else name
            action, _, target = name.partition(":")
            self._actions().get(action, lambda _: None)(target)
        self._settle()

    def _actions(self) -> dict:
        return {"up": lambda _: self._move(-1), "down": lambda _: self._move(1), "enter": lambda _: self._enter(),
                "pin": lambda _: self._pin(), "search": lambda _: self._search(), "older": lambda _: self._toggle_older(),
                "escape": lambda _: setattr(self.ui, "query", ""), "quit": lambda _: setattr(self, "running", False),
                "click": self._select, "double": lambda target: (self._select(target), self._enter())}

    def _typed(self, name: str) -> bool:
        """While searching, characters go into the query; Enter or Esc stops typing. Other keys still work."""
        if name.startswith("char:"):
            self.ui.query += name[5:]
        elif name == "backspace":
            self.ui.query = self.ui.query[:-1]
        elif name in ("enter", "escape"):
            self.ui.searching = False
        else:
            return False
        return True

    def _move(self, step: int) -> None:
        self.ui.selected = move(keys_of(self.body()), self.ui.selected, step)

    def _select(self, key: str) -> None:
        if key in keys_of(self.body()):
            self.ui.selected = key

    def _enter(self) -> None:
        kind, _, ident = self.ui.selected.partition(":")
        if kind == "p":
            self.ui.collapsed ^= {ident}
        elif kind == "older":
            self._toggle_older()
        elif kind in _LIVE:
            self._open_live(ident)
        elif kind in _RESUMABLE:
            self._resume(ident)

    def _open_live(self, session_id: str) -> None:
        session = self._session(session_id) or {}
        conversation, done = session.get("conversation") or session_id, session.get("status") == "done"
        if done:
            self._core.mark_seen(conversation)
            self._refresh_state()
        problem = self._effects.focus(conversation)  # through the iTerm2 script, which knows the session's tab
        if problem is None:  # it runs in the background and there's no script to open it with: hand out its command
            return self._copy_command(conversation)  # not `_resume`: `focus` already tried to open it
        if problem:
            self._say("Marked as seen." if done else problem)

    def _resume(self, conversation_id: str) -> None:
        opened = self._effects.open(conversation_id)  # a new iTerm2 tab, when the iTerm2 script is there to open it
        if opened is not None:
            return self._say(opened or "Opened in a new iTerm2 tab.")
        self._copy_command(conversation_id)

    def _copy_command(self, conversation_id: str) -> None:
        command, problem = self._core.resume_command(conversation_id)
        if problem:
            return self._say(problem)
        copied = self._effects.copy(command)
        self._say(f"Copied, paste it into a terminal: {command}" if copied else f"Run this in a terminal: {command}")

    def _pin(self) -> None:
        kind, _, ident = self.ui.selected.partition(":")
        session = self._session(ident) if kind in _LIVE else None
        conversation, pinned = (session.get("conversation"), session.get("pinned")) if session else (ident, kind == "c")
        if kind not in _LIVE + _RESUMABLE or not conversation:
            return self._say("Only conversations can be pinned.")
        self._core.pin(conversation, not pinned)
        self._refresh_state()
        self._refresh_history()
        self._say("Unpinned." if pinned else "Pinned.")

    def _search(self) -> None:
        self.ui.older_open, self.ui.searching = True, True
        self._refresh_history()

    def _toggle_older(self) -> None:
        self.ui.older_open = not self.ui.older_open

    def _session(self, session_id: str) -> Optional[dict]:
        sessions = (s for project in self._state["projects"] for s in project["sessions"])
        return next((s for s in sessions if s["id"] == session_id), None)

    def _refresh_state(self) -> None:
        self._state, self._state_at = self._core.state(), self._clock()
        asyncio.run(self._alerts.update(self._state))

    def _refresh_history(self) -> None:
        self._history, self._history_at = self._core.history(), self._clock()

    def _settle(self) -> None:
        self.ui.selected = move(keys_of(self.body()), self.ui.selected, 0)

    def _say(self, text: str) -> None:
        self.message, self._message_at = text, self._clock()

    async def _notify(self, session_id: str, message: str) -> None:
        if self._core.should_notify(session_id, self._effects.iterm_script_running()):
            self._effects.notify(message)
