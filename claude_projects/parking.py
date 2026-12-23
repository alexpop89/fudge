"""Parking: ends the Claude Code process of a finished or idle conversation, which stays listed and resumes whole.

One park at a time, under a lock never waited for. A pid gets reused, so the process must have started when Claude's
registry says. Unsure means no. The registry is read again last, then SIGTERM, never SIGKILL; a prompt can still race it.
"""
from __future__ import annotations

import contextlib
import fcntl
import math
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Callable, Optional

from .claude_registry import ClaudeRegistry, pid_alive
from .events import DONE, IDLE
from .history_index import DirectTranscripts
from .local_core import UNKNOWN_CONVERSATION, LocalPaths
from .parked import ParkStore
from .registry_source import RegistrySessionSource
from .resumer import folder_problem
from .seen_store import SeenStore, number
from .session_details import Details, DetailsLookup
from .status_store import StatusStore
from .transcripts import is_session_id

NOT_OPEN = "That conversation isn't open."
OPEN_TWICE = "That conversation is open more than once."
NOT_IDLE = "That conversation isn't idle."
BACKGROUND_WORK = "That conversation has background work running."
LOOK_UNKNOWN = "Can't tell when you last looked at that conversation."
TOO_SOON = "It's too soon to park that conversation."
SCHEDULED = "That conversation has something scheduled."
SCHEDULE_UNKNOWN = "Can't tell whether that conversation has something scheduled."
ALREADY_ASKED = "Fudge already asked that conversation to close."
UNCONFIRMED = "Can't confirm it's safe to close that conversation."
BUSY = "Another park is running."
USAGE = "usage: fudge --park <conversation id> <seconds>"
# Its own code because it alone is worth asking again: the lock is held for a moment, every other refusal stands.
_BUSY_EXIT = 2
# The words Claude Code files procStart in, whatever this Mac's time zone and language.
_PS_ENV = {"TZ": "UTC0", "LC_ALL": "C"}


@dataclass(frozen=True)
class Machine:
    """What parking reads and acts on. No field has a default, so a test that forgets one reaches no real process."""
    paths: LocalPaths
    alive: Callable[[int], bool]
    kill: Callable[[int, int], None]
    started: Callable[[int], str]
    clock: Callable[[], float]

    def registry(self) -> ClaudeRegistry:
        return ClaudeRegistry(self.paths.registry, self.alive)


def this_mac() -> Machine:
    return Machine(LocalPaths(), pid_alive, os.kill, process_started, time.time)


def process_started(pid: int, run=subprocess.run) -> str:
    """The process's start as `ps` words it, "" when it can't say."""
    command = ["/bin/ps", "-o", "lstart=", "-p", str(pid)]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        return run(command, env=_PS_ENV, capture_output=True, text=True, check=True).stdout.strip()
    return ""


def park(conversation_id: str, minimum: float, machine: Machine) -> str:
    """"" once the conversation's process has been asked to close, otherwise why it wasn't."""
    path = machine.paths.parked.with_name("park.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as lock:  # closing it gives the lock back
        return _park(conversation_id, minimum, machine) if _locked(lock) else BUSY


def _locked(lock) -> bool:
    with contextlib.suppress(BlockingIOError):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    return False


def _park(conversation_id: str, minimum: float, machine: Machine) -> str:
    source = RegistrySessionSource(machine.registry(), DirectTranscripts(machine.paths.projects))
    found = [snapshot for snapshot in source.snapshots() if snapshot.session_id == conversation_id]
    if len(found) != 1:
        return OPEN_TWICE if found else NOT_OPEN
    return _Attempt(found[0], minimum, machine).end()


class _Attempt:
    """One park of one open session, under the lock. Each check answers with its reason, or ""."""

    def __init__(self, snapshot, minimum: float, machine: Machine):
        self._snapshot, self._minimum, self._machine = snapshot, minimum, machine
        self._registry = machine.registry()
        self._seen = SeenStore(machine.paths.seen, clock=machine.clock)
        self._entry = self._registry.entry_for_pid(snapshot.pid)

    def end(self) -> str:
        if not _identified(self._entry, self._snapshot, self._machine.started(self._snapshot.pid)):
            return UNCONFIRMED
        lookup = DetailsLookup(StatusStore(self._machine.paths.status), self._machine.registry(), self._seen)
        details = lookup.details_for(self._snapshot)
        return self._problem(details) or self._signal(details)

    def _problem(self, details: Details) -> str:
        """In this order, and the registry is read again only once everything else agrees."""
        return (_state_problem(details) or self._look_problem(details) or self._age_problem(details)
                or self._schedule_problem() or self._asked_problem(details) or self._reopen_problem()
                or self._last_read_problem())

    def _look_problem(self, details: Details) -> str:
        """By itself Fudge parks an idle one only after you left it: otherwise its last look dates nothing."""
        if details.status != IDLE or self._minimum <= 0:
            return ""
        away, started = self._seen.away(self._snapshot.session_id), number(self._entry.get("startedAt"))
        return "" if away is not None and started is not None and away > started / 1000 else LOOK_UNKNOWN

    def _age_problem(self, details: Details) -> str:
        """Finished counts from the finish, an idle one from your last look."""
        began = details.since if details.status == DONE else self._seen.last_seen(self._snapshot.session_id)
        return TOO_SOON if self._machine.clock() - began < self._minimum else ""

    def _schedule_problem(self) -> str:
        """Only a plain False goes on: a record without the field means nobody knows."""
        scheduled = (StatusStore(self._machine.paths.status).read(self._snapshot.session_id) or {}).get("scheduled")
        if scheduled is False:
            return ""
        return SCHEDULED if scheduled is True else SCHEDULE_UNKNOWN

    def _asked_problem(self, details: Details) -> str:
        """A record of this very finish: it was asked to close and is still here, so it gets no second signal."""
        record = ParkStore(self._machine.paths.parked).all().get(self._snapshot.session_id, {})
        return ALREADY_ASKED if record.get("since") == details.since else ""

    def _reopen_problem(self) -> str:
        """A parked row has to open again, so this asks what `--resume` will ask."""
        found = DirectTranscripts(self._machine.paths.projects).get(self._snapshot.session_id)
        return (folder_problem(found[0].cwd) or "") if found else UNKNOWN_CONVERSATION

    def _last_read_problem(self) -> str:
        """The last read before the signal: the same entry still, and one that may be closed."""
        # shortcut: a prompt sent in the last 25 ms ends with the process, until Claude reports one as it arrives
        latest = self._registry.entry_for_pid(self._snapshot.pid)
        return "" if latest == self._entry and _closable(latest) else UNCONFIRMED

    def _signal(self, details: Details) -> str:
        """The record goes first, so a Fudge that dies here still leaves the row listed."""
        ParkStore(self._machine.paths.parked).mark(self._snapshot.session_id, details, self._snapshot.pid)
        with contextlib.suppress(ProcessLookupError):  # it exited on its own, which is what was asked
            self._machine.kill(self._snapshot.pid, signal.SIGTERM)
        return ""


def _identified(entry: dict, snapshot, started: str) -> bool:
    """The entry is this pid's and still on the listed conversation, and the process started when it says.
    `ps` pads a one-digit day, so the two times are compared word by word."""
    listed = (entry.get("pid"), entry.get("sessionId")) == (snapshot.pid, snapshot.session_id)
    stamp = entry.get("procStart")
    return listed and isinstance(stamp, str) and bool(started.split()) and stamp.split() == started.split()


def _closable(entry: dict) -> bool:
    """"idle" in Claude's own word, never merely not busy, in a terminal, with nothing moved to a background job."""
    idle_here = entry.get("status") == "idle" and entry.get("kind") in (None, "interactive")
    return idle_here and entry.get("parkedJobId") is None


def _state_problem(details: Details) -> str:
    if details.status not in (DONE, IDLE) or details.since is None:
        return NOT_IDLE
    # shortcut: a process Claude Code doesn't report (one started with &) isn't protected, until Claude lists those
    return BACKGROUND_WORK if details.agents else ""


def cli_park(conversation_id: str, seconds_text: str, machine: Optional[Machine] = None) -> int:
    """`fudge --park <id> <seconds>`: exit 0 asked to close, 1 refused, 2 another park runs; why goes to stderr."""
    minimum = _minimum(seconds_text)
    usable = is_session_id(conversation_id) and minimum is not None
    problem = park(conversation_id, minimum, machine or this_mac()) if usable else USAGE
    if not problem:
        return 0
    print(problem, file=sys.stderr)
    return _BUSY_EXIT if problem == BUSY else 1


def _minimum(text: str) -> Optional[float]:
    """nan would pass every age check and inf none, so only a finite number of at least 0 will do."""
    with contextlib.suppress(ValueError):
        seconds = float(text)
        return seconds if math.isfinite(seconds) and seconds >= 0 else None
    return None
