"""Reads Claude Code's live session registry (~/.claude/sessions/<pid>.json).

This is Claude Code's internal file, not a public API, so every field is treated as optional.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Set, Tuple

from .events import BACKGROUND, IDLE, WAITING, WORKING
from .transcripts import is_session_id

DEFAULT_DIR = Path.home() / ".claude" / "sessions"
_JOB_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")  # it is typed into a terminal, so nothing a shell or a tty acts on
# "shell": the turn ended but a background shell (a build, a test run) still runs, so it is neither working nor idle.
_PANEL_STATUS = {"busy": WORKING, "shell": BACKGROUND, "waiting": WAITING, "idle": IDLE}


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

    def background(self) -> Dict[str, str]:
        """conversation id -> the id `claude attach` takes, for each one the background service runs."""
        return {entry["sessionId"]: entry["jobId"] for entry in self._live_entries() if _attachable(entry)}

    def entry_for_job(self, job: str) -> dict:
        """The background session `claude attach <job>` shows, so its tab reads as that conversation; {} for no job."""
        if not job:
            return {}
        return next((entry for entry in self._live_entries() if _attachable(entry) and entry["jobId"] == job), {})

    def parked_on(self, entry: dict) -> dict:
        """The background session a process left in its tab shows (left arrow), {} for one that shows its own. A
        background session has no tab, so it is never one, and no row can hide itself."""
        # shortcut: a tab that then opens another background session still reads as this one; revisit when Claude
        # records which one a tab shows.
        return {} if is_background(entry) else self.entry_for_job(entry.get("parkedJobId"))

    def left_behind(self, conversation: str) -> List[str]:
        """parked_on the other way round: the open conversations whose process is parked on this one. From one listing,
        as asking parked_on about each would read the registry once for every entry in it."""
        entries = [entry for _, entry in self.live_entries()]
        jobs = [entry["jobId"] for entry in entries if _attachable(entry) and entry["sessionId"] == conversation]
        return [entry["sessionId"] for entry in entries
                if is_conversation(entry) and not is_background(entry) and entry.get("parkedJobId") in jobs]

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


def is_background(entry: dict) -> bool:
    """A session Claude Code's background service runs, moved there from a terminal or started there: it has no
    terminal of its own."""
    return entry.get("kind") == "bg"


def is_conversation(entry: dict) -> bool:
    """A session someone works in, not the spare process the background service keeps warm. Headless `claude -p`
    runs also register as interactive, but with an SDK entrypoint."""
    headless = str(entry.get("entrypoint") or "").startswith("sdk")
    hosted = entry.get("kind") in (None, "interactive") or is_background(entry) and not entry.get("spare")
    return hosted and not headless and is_session_id(entry.get("sessionId"))


def _attachable(entry: dict) -> bool:
    """A background conversation, not the service's warm spare, with ids that are safe to use."""
    job = entry.get("jobId")
    named = is_session_id(entry.get("sessionId")) and isinstance(job, str) and _JOB_ID.fullmatch(job) is not None
    return is_background(entry) and not entry.get("spare") and named


def attach_command(job: str) -> str:
    """Opens a background conversation in a terminal. `command` passes over an alias: with a flag before `attach`,
    Claude Code starts a new session with these words as its prompt instead (seen on 2.1.356)."""
    return f"command claude attach {job}"


def panel_status(entry: dict) -> Optional[str]:
    return _PANEL_STATUS.get(entry.get("status"))


def user_name(entry: dict) -> str:
    """Only names the user chose. Derived ones like 'byte-d5' say less than the terminal title."""
    name = entry.get("name")
    return name if entry.get("nameSource") == "user" and isinstance(name, str) else ""
