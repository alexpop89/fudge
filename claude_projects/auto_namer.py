"""Names unnamed Claude conversations: five minutes after one starts or resumes, types /rename with a name for
the whole conversation. A name the user gave always wins; a named conversation is never touched.

Typing is guarded exactly like the panel's own rename: only while Claude is idle at an empty input box.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Callable, Dict, Optional, Sequence, Set

from .claude_registry import panel_status
from .events import IDLE
from .renamer import input_box_is_empty

DELAY_SECONDS = 5 * 60
_FIRST_TURN_MS = 10_000  # a status change this long after start means a turn ran; Claude can't name an empty chat


class AutoNamer:
    """registry: entry_for_pid. terminal: screen_lines, send_text. suggest(session_id): a name, or None to skip."""

    def __init__(self, registry, terminal, suggest: Callable[[str], Optional[str]]):
        self._registry, self._terminal, self._suggest = registry, terminal, suggest
        self._done: Set[str] = set()  # Claude conversations already renamed, or left alone for good
        self._names: Dict[str, Optional[str]] = {}  # suggestions waiting for a safe moment to type

    async def tick(self, snapshots: Sequence, now: float) -> None:
        for snapshot in snapshots:
            session_id = self._due(snapshot.pid, now)
            if session_id:
                await self._consider(snapshot, session_id)

    def _due(self, pid: Optional[int], now: float) -> Optional[str]:
        entry = self._registry.entry_for_pid(pid)
        session_id = entry.get("sessionId")
        due = isinstance(session_id, str) and session_id not in self._done and waiting_for_a_name(entry, now)
        return session_id if due else None

    async def _consider(self, snapshot, session_id: str) -> None:
        if session_id not in self._names:  # asking can take seconds, so ask once and keep the answer
            self._names[session_id] = await asyncio.to_thread(self._suggest, session_id)
        name = self._names[session_id]
        if name is None:
            self._done.add(session_id)
        elif await self._safe_to_type(snapshot):
            self._done.add(session_id)
            logging.info("Fudge named conversation %s %r", session_id, name)
            await self._terminal.send_text(snapshot.session_id, f"/rename {name}\r")

    async def _safe_to_type(self, snapshot) -> bool:
        """Checked again right before typing, since the transcript lookup can take a moment."""
        idle = panel_status(self._registry.entry_for_pid(snapshot.pid)) == IDLE
        return idle and input_box_is_empty(await self._terminal.screen_lines(snapshot.session_id))


def waiting_for_a_name(entry: dict, now: float) -> bool:
    started, changed = _number(entry.get("startedAt")), _number(entry.get("statusUpdatedAt"))
    if started is None or changed is None or entry.get("nameSource") == "user":
        return False
    ran_a_turn, old_enough = changed - started > _FIRST_TURN_MS, now * 1000 - started >= DELAY_SECONDS * 1000
    return panel_status(entry) == IDLE and ran_a_turn and old_enough


def _number(value) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None
