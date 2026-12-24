"""What the Claude Code pane shows, cheap enough to rebuild every few seconds and shared through one cache file.

Only the transcripts of open and pinned conversations are read, never the whole history, and every Claude session's
pane reads the same cache file, so many open sessions don't mean many rebuilds. `fudge --json` runs this.
"""
from __future__ import annotations

import json
import os
import shlex
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

from .claude_registry import ClaudeRegistry, attach_command, pid_alive
from .events import DONE, IDLE
from .history_index import DirectTranscripts
from .desktop import iterm_script_running
from .local_core import LocalCore, LocalPaths, resume_problem
from .moves import FollowingRegistry
from .parked import ParkedConversations, ParkStore
from .pins import FollowingPins, PinnedConversations, PinStore
from .projects import ProjectResolver
from .registry_source import RegistrySessionSource
from .resumer import ALREADY_OPEN
from .seen_store import SeenStore
from .session_details import DetailsLookup
from .status_store import StatusStore, default_dir
from .transcripts import is_session_id, read_conversation_fast
from .usage import UsageReader
from .view_model import ViewBuilder

CACHE_FILE = default_dir(os.environ).parent / "pane-state.json"
HISTORY_FILE = CACHE_FILE.with_name("pane-history.json")


class _PinnedOnly:
    """An index of just the pinned conversations and what they were moved on to, all PinnedConversations needs."""

    def __init__(self, pins: PinStore, transcripts: DirectTranscripts):
        self._pins, self._transcripts = FollowingPins(pins, transcripts), transcripts

    def entries(self):
        return [found for found in map(self._transcripts.get, sorted(self._pins.ids())) if found]


def build_snapshot(paths: LocalPaths = LocalPaths(), alive: Callable[[int], bool] = pid_alive,
                   reader: Callable = read_conversation_fast) -> dict:
    registry, transcripts, pins = ClaudeRegistry(paths.registry, alive), DirectTranscripts(paths.projects, reader), PinStore(paths.pins)
    resolver, seen, parked = ProjectResolver(), SeenStore(paths.seen), ParkStore(paths.parked)
    pinned = PinnedConversations(pins, _PinnedOnly(pins, transcripts), resolver)
    closed = ParkedConversations(pinned, parked, resolver)
    builder = ViewBuilder(DetailsLookup(StatusStore(paths.status), FollowingRegistry(registry), seen), resolver, closed, home=paths.home)
    snapshots = RegistrySessionSource(registry, transcripts).snapshots()
    parked.forget_reopened(snapshots)  # the very list the rows come from: a record ends when an open row replaces it
    view = _with_background(_with_last_look(builder.build(snapshots), seen), registry.background())
    # can_park: an install folder older than `--park` sends none, so the pane offers no Park there
    return dict(view, usage=UsageReader(paths.usage)(), can_park=True)


def _with_last_look(view: dict, seen: SeenStore) -> dict:
    """Adds `seen`, your last look, to each row that is idle, done or parked. Others go without: asking for a look
    that was never recorded records one."""
    for row in _rows(view):
        if row["status"] in (IDLE, DONE) or row.get("parked"):
            row["seen"] = seen.last_seen(row["conversation"])
    return view


def _with_background(view: dict, background) -> dict:
    """Adds `background` to each row showing a conversation Claude Code runs in the background: Fudge never closes
    one, so the pane offers no Park there."""
    for row in _rows(view):
        if row["conversation"] in background:
            row["background"] = True
    return view


def _rows(view: dict):
    return (row for project in view["projects"] for row in project["sessions"])


def resume_command(session_id: str, paths: LocalPaths = LocalPaths(), alive: Callable[[int], bool] = pid_alive):
    """(command to paste into a terminal, "") or ("", why not), reading only that conversation's transcript."""
    registry = ClaudeRegistry(paths.registry, alive)
    job = registry.background().get(session_id)
    if job:
        return attach_command(job), ""
    if session_id in registry.live_session_ids():
        return "", ALREADY_OPEN
    found = DirectTranscripts(paths.projects).get(session_id) if is_session_id(session_id) else None
    problem = resume_problem(found)
    return ("", problem) if problem else (f"cd {shlex.quote(found[0].cwd)} && claude --resume {session_id}", "")


def print_resume_command(session_id: str) -> int:
    command, problem = resume_command(session_id)
    print(command or problem, file=sys.stdout if command else sys.stderr)
    return 0 if command else 1


def write_cache(snapshot: dict, path: Path = CACHE_FILE, clock: Callable[[], float] = time.time) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w") as handle:
        json.dump(dict(snapshot, at=clock()), handle)
    os.replace(tmp_path, path)


def print_snapshot() -> None:
    # the pane reads iTerm2's tab map, and leaves the front conversation's seen mark to the script, only while it runs
    snapshot = dict(build_snapshot(), iterm_panel=iterm_script_running())
    write_cache(snapshot)
    json.dump(snapshot, sys.stdout)


def print_history(core: Optional[LocalCore] = None, path: Path = HISTORY_FILE) -> None:
    """Older conversations for the pane. This reads every transcript (seconds on a big history), so the pane asks only
    while that section is open, and keeps the answer in a cache file every other session's pane reuses."""
    history = (core or LocalCore()).history()
    write_cache(history, path)
    json.dump(history, sys.stdout)
