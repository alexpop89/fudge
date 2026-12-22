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

from .claude_registry import ClaudeRegistry, pid_alive
from .history_index import Found
from .desktop import iterm_panel_running
from .local_core import UNKNOWN_CONVERSATION, LocalCore, LocalPaths
from .parked import ParkedConversations, ParkStore
from .pins import PinnedConversations, PinStore
from .projects import ProjectResolver
from .registry_source import RegistrySessionSource
from .resumer import ALREADY_OPEN, folder_problem
from .seen_store import SeenStore
from .session_details import DetailsLookup
from .status_store import StatusStore, default_dir
from .transcripts import is_session_id, read_conversation_fast
from .usage import UsageReader
from .view_model import ViewBuilder

CACHE_FILE = default_dir(os.environ).parent / "pane-state.json"
HISTORY_FILE = CACHE_FILE.with_name("pane-history.json")


class DirectTranscripts:
    """get(session_id) -> (Conversation, mtime), reading just that conversation's transcript."""

    def __init__(self, projects: Path, reader: Callable = read_conversation_fast):
        self._projects, self._reader = Path(projects), reader

    def get(self, session_id: str) -> Optional[Found]:
        # the newest file, and a link over the file it points at, as HistoryIndex chooses
        paths = sorted(self._projects.glob(f"*/{session_id}.jsonl"), key=lambda path: (path.stat().st_mtime, path.is_symlink()))
        conversation = self._reader(paths[-1]) if paths else None
        return (conversation, paths[-1].stat().st_mtime) if conversation else None


class _PinnedOnly:
    """An index of just the pinned conversations, which is all PinnedConversations needs."""

    def __init__(self, pins: PinStore, transcripts: DirectTranscripts):
        self._pins, self._transcripts = pins, transcripts

    def entries(self):
        return [found for found in map(self._transcripts.get, sorted(self._pins.ids())) if found]


def build_snapshot(paths: LocalPaths = LocalPaths(), alive: Callable[[int], bool] = pid_alive,
                   reader: Callable = read_conversation_fast) -> dict:
    registry, transcripts, pins = ClaudeRegistry(paths.registry, alive), DirectTranscripts(paths.projects, reader), PinStore(paths.pins)
    resolver, seen = ProjectResolver(), SeenStore(paths.seen)
    pinned = PinnedConversations(pins, _PinnedOnly(pins, transcripts), resolver)
    closed = ParkedConversations(pinned, ParkStore(paths.parked, seen), resolver)
    builder = ViewBuilder(DetailsLookup(StatusStore(paths.status), registry, seen), resolver, closed, home=paths.home)
    return dict(builder.build(RegistrySessionSource(registry, transcripts).snapshots()), usage=UsageReader(paths.usage)())


def resume_command(session_id: str, paths: LocalPaths = LocalPaths(), alive: Callable[[int], bool] = pid_alive):
    """(command to paste into a terminal, "") or ("", why not), reading only that conversation's transcript."""
    if session_id in ClaudeRegistry(paths.registry, alive).live_session_ids():
        return "", ALREADY_OPEN
    found = DirectTranscripts(paths.projects).get(session_id) if is_session_id(session_id) else None
    problem = folder_problem(found[0].cwd) if found else UNKNOWN_CONVERSATION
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
    snapshot = dict(build_snapshot(), iterm_panel=iterm_panel_running())  # the pane stays closed while iTerm2 has its panel
    write_cache(snapshot)
    json.dump(snapshot, sys.stdout)


def print_history(core: Optional[LocalCore] = None, path: Path = HISTORY_FILE) -> None:
    """Older conversations for the pane. This reads every transcript (seconds on a big history), so the pane asks only
    while that section is open, and keeps the answer in a cache file every other session's pane reuses."""
    history = (core or LocalCore()).history()
    write_cache(history, path)
    json.dump(history, sys.stdout)
