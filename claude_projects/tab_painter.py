"""Colors the iTerm2 tab of each Claude session that waits on you or finished while you were away."""
from __future__ import annotations

from typing import Awaitable, Callable, Dict, Mapping, Optional

from .events import CLOSED, DONE, WAITING

PAINTED = frozenset({WAITING, DONE})
Paint = Callable[[str, Optional[str]], Awaitable[None]]  # paint(session_id, status); None clears the tab color


class TabPainter:
    def __init__(self, paint: Paint):
        self._paint = paint
        self._shown: Optional[Dict[str, str]] = None  # None until the first update, which paints every Claude tab

    async def update(self, statuses: Mapping[str, str]) -> None:
        wanted = {session_id: status for session_id, status in statuses.items() if status in PAINTED}
        shown = self._shown if self._shown is not None else {session_id: "?" for session_id in statuses}
        for session_id in set(wanted) | set(shown):
            if wanted.get(session_id) != shown.get(session_id):
                await self._paint(session_id, wanted.get(session_id))
        self._shown = wanted


def conversations_of(state: dict) -> Dict[str, str]:
    """iTerm2 session id -> the Claude conversation it holds, for marking the one in front of you seen."""
    return {session["id"]: session["conversation"] for project in state["projects"] for session in project["sessions"]
            if session["status"] != CLOSED and session.get("conversation")}


def statuses_of(state: dict) -> Dict[str, str]:
    """iTerm2 session id -> status; pinned closed conversations have no session, so they are left out."""
    return {session["id"]: session["status"] for project in state["projects"] for session in project["sessions"]
            if session["status"] != CLOSED}
