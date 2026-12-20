"""Links a headless `claude -p` run (a build) to the session that launched it.

An attended session names itself to everything it launches: at SessionStart it appends an export of its own id to the
file Claude Code hands that hook, which Claude sources before each Bash command, so a run started from that session's
Bash inherits LAUNCHER_ENV. The run's own hooks read it and file the run under status/builds/<launcher id>/, apart from
the launcher's own records, which its turn ends prune and its SessionStart clears. A reader lists them under the
launcher's conversation id (running_builds), so every panel finds them whatever key it uses for the session.
"""
from __future__ import annotations

import contextlib
import time
from pathlib import PurePath
from typing import Callable, List, Mapping, Set

from .status_store import StatusStore
from .subagents import running_agents
from .transcripts import is_session_id

LAUNCHER_ENV = "FUDGE_LAUNCHED_BY"
_ENV_FILE_VAR = "CLAUDE_ENV_FILE"  # Claude Code gives it to SessionStart hooks only
_FOLDER = "builds"
_START, _END, _COMPACT = "SessionStart", "SessionEnd", "compact"  # Claude Code's event and source names


def name_launcher(payload: dict, env: Mapping[str, str]) -> None:
    """Exports the session's id to what it launches, through the env file Claude Code gives its SessionStart hook.
    The id goes in only if it is a strict session id, since Claude sources the file as shell. The line starts on a
    new line, so a neighbour's missing final newline cannot join the two. A failure is swallowed, as a hook's must be."""
    path, session_id = env.get(_ENV_FILE_VAR), payload.get("session_id")
    if path and payload.get("hook_event_name") == _START and is_session_id(session_id):
        with contextlib.suppress(OSError), open(path, "a", encoding="utf-8") as env_file:
            env_file.write(f"\nexport {LAUNCHER_ENV}={session_id}\n")


def track_build(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    """Files an unattended run under the session that launched it while the run lives; store is the status root.
    It does nothing unless the run and its launcher both have a session id, and never touches the launcher's records."""
    launcher, build = env.get(LAUNCHER_ENV), payload.get("session_id")
    # shortcut: `claude -p` fires SessionEnd when it exits (seen on 2.1.353), but a build that crashes leaves its file
    # behind, which readers hide by registry liveness; prune builds/ if it ever grows.
    if is_session_id(launcher) and is_session_id(build):
        with contextlib.suppress(OSError):
            _file_or_remove(payload, store.child(_FOLDER).child(launcher), build)


def running_builds(store: StatusStore, launcher: str, live_ids: Callable[[], Set[str]]) -> List[dict]:
    """The builds filed under a launcher that Claude still lists as running, as rows like a subagent's; store is the
    status root. The registry is asked only when there are rows, and a build that ended without its SessionEnd is hidden."""
    rows = running_agents(store.child(_FOLDER).child(launcher)) if is_session_id(launcher) else []
    live = live_ids() if rows else set()
    return [row for row in rows if row["id"] in live]


def _file_or_remove(payload: dict, builds: StatusStore, build: str) -> None:
    event = payload.get("hook_event_name")
    if event == _START and payload.get("source") != _COMPACT:  # compaction restarts the run; it keeps its start time
        builds.write(build, {"type": "build", "description": _folder_name(payload), "started": time.time()})
    elif event == _END:
        builds.delete(build)


def _folder_name(payload: dict) -> str:
    cwd = payload.get("cwd")
    return PurePath(cwd).name if isinstance(cwd, str) else ""
