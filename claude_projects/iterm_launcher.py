"""Opens a new iTerm2 tab that resumes a Claude conversation (duck-typed against iterm2, no import)."""
from __future__ import annotations

import logging
import shlex
from typing import Awaitable, Callable

from .claude_registry import attach_command


class LaunchFailed(Exception):
    """iTerm2 could not open the tab or accept the command."""


def resume_command(cwd: str, session_id: str) -> str:
    """Typed into a login shell, so the user's own rc files and PATH decide where `claude` comes from."""
    return f"cd {shlex.quote(cwd)} && claude --resume {shlex.quote(session_id)}\r"


class ItermLauncher:
    """create_tab: async () -> tab or None, a new tab in whichever window has focus."""

    def __init__(self, create_tab: Callable[[], Awaitable]):
        self._create_tab = create_tab

    async def open(self, cwd: str, session_id: str) -> str:
        """Resumes the conversation in a new tab and returns the tab's iTerm2 session id."""
        return await self._type(resume_command(cwd, session_id))

    async def attach(self, job: str) -> str:
        """The same, for a conversation the background service runs."""
        return await self._type(attach_command(job) + "\r")

    async def _type(self, command: str) -> str:
        try:
            session = _tab_session(await self._create_tab())
            await session.async_send_text(command, suppress_broadcast=True)
            await session.async_activate(select_tab=True, order_window_front=True)
            return session.session_id
        except Exception as error:  # noqa: BLE001 - iTerm2 raises its own types; the caller only needs "failed"
            logging.warning("Fudge could not open a resume window: %r", error)
            raise LaunchFailed(str(error)) from error


def _tab_session(tab):
    session = tab.current_session if tab else None
    if session is None:
        raise LaunchFailed("the new tab has no session")
    return session
