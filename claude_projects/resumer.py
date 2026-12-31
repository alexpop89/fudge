"""Decides whether a past conversation can be resumed, then has the launcher open it in a new tab."""
from __future__ import annotations

import asyncio
import os
from collections import defaultdict
from typing import Optional, Union

from .iterm_launcher import LaunchFailed
from .transcripts import Conversation

ALREADY_OPEN = "That conversation is already open."
NO_FOLDER = "That conversation's folder no longer exists."
NO_WINDOW = "Couldn't open a new iTerm2 tab."
UNSAFE_FOLDER = "That conversation's folder name has control characters, so it can't be typed safely."


class Resumer:
    """transcripts() -> DirectTranscripts, made anew for each lookup, so a long-running script sees what was written
    since. opened: live_session_ids(), remember(id, tab), job_of(id).
    launcher: async open(cwd, id) or attach(job) -> the new tab's iTerm2 session id."""

    def __init__(self, transcripts, opened, launcher):
        self._transcripts, self._opened, self._launcher = transcripts, opened, launcher
        self._locks = defaultdict(asyncio.Lock)

    async def resume(self, session_id: str) -> Optional[dict]:
        """None: no such listed conversation. Otherwise {"ok": True} or {"ok": False, "error"}."""
        # A second open of the same conversation waits, then finds the tab the first one remembered in _open.
        async with self._locks[session_id]:
            job = await asyncio.to_thread(self._opened.job_of, session_id)
            if job:  # the background service runs it: resuming would start a second copy
                return await self._attach(job)
            checked = await asyncio.to_thread(self._check, session_id)
            return await self._open(checked) if isinstance(checked, Conversation) else checked

    async def _attach(self, job: str) -> dict:
        try:
            await self._launcher.attach(job)
        except LaunchFailed:
            return _refusal(NO_WINDOW)
        return {"ok": True}

    def _check(self, session_id: str) -> Union[None, Conversation, dict]:
        found = self._transcripts().get(session_id)
        if found is None:
            return None
        if session_id in self._opened.live_session_ids():
            return _refusal(ALREADY_OPEN)
        return _folder_refusal(found[0].cwd) or found[0]

    async def _open(self, conversation: Conversation) -> dict:
        try:
            tab_id = await self._launcher.open(conversation.cwd, conversation.session_id)
        except LaunchFailed:
            return _refusal(NO_WINDOW)
        self._opened.remember(conversation.session_id, tab_id)
        return {"ok": True}


def _folder_refusal(cwd: str) -> Optional[dict]:
    problem = folder_problem(cwd)
    return _refusal(problem) if problem else None


def folder_problem(cwd: str) -> Optional[str]:
    """The command is typed into a terminal, so a control character would act as a keystroke, not as text."""
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in cwd):
        return UNSAFE_FOLDER
    return None if os.path.isdir(cwd) else NO_FOLDER


def _refusal(message: str) -> dict:
    return {"ok": False, "error": message}
