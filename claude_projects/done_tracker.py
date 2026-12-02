"""Marks Claude sessions that finished a turn while you weren't looking at them, until you look at them.

"Looking" means the session is the selected one in iTerm2's front window while iTerm2 is the active app.
Sessions already idle when the panel starts are not marked, so a restart never floods the Finished list.
"""
from __future__ import annotations

from typing import Dict, FrozenSet, Mapping, Optional

from .events import DONE, IDLE, WAITING, WORKING

_BUSY = frozenset({WORKING, WAITING})


class DoneTracker:
    """update() runs on the event loop; status_for() is read from worker threads, so the set is swapped whole."""

    def __init__(self):
        self._last: Dict[str, str] = {}
        self._done: FrozenSet[str] = frozenset()

    def update(self, statuses: Mapping[str, str], focused: Optional[str]) -> None:
        current = {session_id: IDLE if status == DONE else status for session_id, status in statuses.items()}
        idle = {session_id for session_id, status in current.items() if status == IDLE}
        finished = {session_id for session_id in idle if self._last.get(session_id) in _BUSY}
        self._done, self._last = frozenset((self._done | finished) & idle - {focused}), current

    def status_for(self, session_id: str, status: str) -> str:
        return DONE if status == IDLE and session_id in self._done else status
