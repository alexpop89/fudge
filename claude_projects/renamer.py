"""Renames a live Claude conversation by typing /rename into its terminal, only when that is safe.

Typing into a terminal is harmless only while Claude sits idle at an empty prompt. During a turn,
a permission dialog or a half-written message the keystrokes could become an answer or a prompt,
so the renamer refuses instead.
"""
from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass
from typing import List, Optional, Sequence

from .claude_registry import panel_status
from .events import IDLE, WAITING, WORKING
from .iterm_terminal import SessionGone

MAX_TITLE = 80
_UNPRINTABLE = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_PROMPT, _RULE = "❯", "─"
_NOT_IDLE = {
    WORKING: "Claude is busy in that session. Try again once it's idle.",
    WAITING: "Claude is waiting for your answer in that session. Rename it after.",
}
_UNSURE = "Couldn't confirm Claude is idle there, so nothing was typed."


class RenameRefused(Exception):
    """Its message is shown to the person using the panel."""


@dataclass(frozen=True)
class Timing:
    confirm_timeout: float = 5.0
    poll_interval: float = 0.1


def clean_title(raw: Optional[str]) -> str:
    title = " ".join(_UNPRINTABLE.sub(" ", raw or "").split())[:MAX_TITLE].strip()
    if not title:
        raise RenameRefused("The name can't be empty.")
    return title


def input_box_is_empty(lines: Sequence[str]) -> bool:
    """Claude's input box is a prompt line between two horizontal rules; idle means a bare prompt."""
    rows = [line.replace("\x00", " ").strip() for line in lines]
    prompts = [index for index, row in enumerate(rows) if row.startswith(_PROMPT)]
    if not prompts:
        return False
    last = prompts[-1]
    return rows[last] == _PROMPT and _is_rule(rows, last - 1) and _is_rule(rows, last + 1)


def _is_rule(rows: List[str], index: int) -> bool:
    row = rows[index] if 0 <= index < len(rows) else ""
    return row.startswith(_RULE) and row.count(_RULE) * 2 >= len(row)


class SessionRenamer:
    def __init__(self, terminal, registry, timing: Timing = Timing()):
        self._terminal, self._registry, self._timing = terminal, registry, timing
        self._lock = asyncio.Lock()

    async def rename(self, session_id: str, raw_name: Optional[str]) -> str:
        title = clean_title(raw_name)
        try:
            async with self._lock:
                return await self._rename_idle_session(session_id, title)
        except SessionGone:
            raise RenameRefused("That session is closed.") from None

    async def _rename_idle_session(self, session_id: str, title: str) -> str:
        pid = await self._terminal.pid_of(session_id)
        _ensure_idle(self._registry.entry_for_pid(pid))
        if not input_box_is_empty(await self._terminal.screen_lines(session_id)):
            raise RenameRefused("There's unsent text in that session's input box.")
        await self._terminal.send_text(session_id, f"/rename {title}\r")
        await self._confirm(pid, title)
        return title

    async def _confirm(self, pid: int, title: str) -> None:
        deadline = time.monotonic() + self._timing.confirm_timeout
        while time.monotonic() < deadline:
            if self._registry.entry_for_pid(pid).get("name") == title:
                return
            await asyncio.sleep(self._timing.poll_interval)
        raise RenameRefused("Typed /rename, but Claude didn't confirm it. Check that session.")


def _ensure_idle(entry: dict) -> None:
    if not entry:
        raise RenameRefused("That session isn't running Claude anymore.")
    status = panel_status(entry)
    if status != IDLE:
        raise RenameRefused(_NOT_IDLE.get(status, _UNSURE))
