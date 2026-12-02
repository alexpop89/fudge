"""Posts a notification each time a Claude session starts waiting on you (a question, a permission, a plan).

Sessions already waiting when the script starts stay quiet, so restarting it never floods you.
"""
from __future__ import annotations

from typing import Awaitable, Callable, Dict, Optional, Set

from .events import WAITING
from .renamer import clean_title

Notify = Callable[[str, str], Awaitable[None]]  # notify(session_id, message)


class WaitingAlerts:
    def __init__(self, notify: Notify):
        self._notify = notify
        self._waiting: Optional[Set[str]] = None  # None until the first update

    async def update(self, state: dict) -> None:
        waiting = waiting_sessions(state)
        new = set(waiting) - self._waiting if self._waiting is not None else set()
        self._waiting = set(waiting)  # recorded first, so a failed notification is not retried every poll
        for session_id in new:
            await self._notify(session_id, clean_title(f"Claude needs you: {waiting[session_id]}"))


def waiting_sessions(state: dict) -> Dict[str, str]:
    """Waiting session ids, each with a label like 'fix pitot drill (airsim)'."""
    return {session["id"]: f"{session['name']} ({project['label']})" for project in state["projects"]
            for session in project["sessions"] if session["status"] == WAITING}
