"""Per-session actions on iTerm2: focus, read the screen, type text (duck-typed against iterm2.App)."""
from __future__ import annotations

from typing import List, Optional

from .iterm_source import as_pid


class SessionGone(Exception):
    """The iTerm2 session is no longer open."""


class ItermTerminal:
    def __init__(self, app):
        self._app = app

    async def focus(self, session_id: str) -> bool:
        session = self._app.get_session_by_id(session_id)
        if session is None:
            return False
        await session.async_activate(select_tab=True, order_window_front=True)
        return True

    async def pid_of(self, session_id: str) -> Optional[int]:
        return as_pid(await self._session(session_id).async_get_variable("jobPid"))

    async def screen_lines(self, session_id: str) -> List[str]:
        contents = await self._session(session_id).async_get_screen_contents()
        return [contents.line(index).string for index in range(contents.number_of_lines)]

    async def send_text(self, session_id: str, text: str) -> None:
        await self._session(session_id).async_send_text(text, suppress_broadcast=True)

    def _session(self, session_id: str):
        session = self._app.get_session_by_id(session_id)
        if session is None:
            raise SessionGone(session_id)
        return session
