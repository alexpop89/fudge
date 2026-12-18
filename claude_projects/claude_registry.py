"""Reads Claude Code's live session registry (~/.claude/sessions/<pid>.json).

This is Claude Code's internal file, not a public API, so every field is treated as optional.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Set, Tuple

from .events import IDLE, WAITING, WORKING

DEFAULT_DIR = Path.home() / ".claude" / "sessions"
# "shell": the turn ended but a background shell (a build, a test run) still runs, so the session is still working.
_PANEL_STATUS = {"busy": WORKING, "shell": WORKING, "waiting": WAITING, "idle": IDLE}


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except PermissionError:
        return True  # it exists; it just belongs to someone else
    except OSError:
        return False
    return True


class ClaudeRegistry:
    def __init__(self, directory: Path = DEFAULT_DIR, alive: Callable[[int], bool] = pid_alive):
        self._dir, self._alive = Path(directory), alive

    def entry_for_pid(self, pid: Optional[int]) -> dict:
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            return {}
        try:
            entry = json.loads((self._dir / f"{pid}.json").read_text())
        except (OSError, ValueError):
            return {}
        return entry if isinstance(entry, dict) else {}

    def live_session_ids(self) -> Set[str]:
        """Conversations open right now in any terminal, whether or not iTerm2 hosts them."""
        ids = (entry.get("sessionId") for entry in self._live_entries())
        return {session_id for session_id in ids if isinstance(session_id, str)}

    def live_entries(self) -> List[Tuple[int, dict]]:
        """(pid, entry) for every Claude process still running."""
        return [(pid, entry) for pid, entry in ((pid, self.entry_for_pid(pid)) for pid in self._pids() if self._alive(pid))
                if entry]

    def _live_entries(self) -> Iterator[dict]:
        return (entry for _, entry in self.live_entries())

    def _pids(self) -> Iterator[int]:
        try:
            names = [path.stem for path in self._dir.glob("*.json")]
        except OSError:
            names = []
        return (int(name) for name in names if name.isascii() and name.isdigit())


def panel_status(entry: dict) -> Optional[str]:
    return _PANEL_STATUS.get(entry.get("status"))


def user_name(entry: dict) -> str:
    """Only names the user chose. Derived ones like 'byte-d5' say less than the terminal title."""
    name = entry.get("name")
    return name if entry.get("nameSource") == "user" and isinstance(name, str) else ""
