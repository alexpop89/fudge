"""Keeps a conversation's background shells and builds listed after /clear, which gives it a new id in the same process.

SessionEnd(clear) hands the old id's shells over in cleared/<claude pid>.json and the SessionStart that follows takes
them: the process id is what the pair shares in any terminal. Its builds stay where they are filed (builds.py); the
new id only takes note of the old one.
"""
from __future__ import annotations

import contextlib
from typing import Dict, Mapping, Optional

from .builds import remember_clear
from .status_store import StatusStore
from .subagents import forget_finished, own_shells
from .transcripts import is_session_id

_PID_VAR = "CLAUDE_PID"  # Claude Code 2.1.214 and later gives it to hook commands
_FOLDER = "cleared"  # in the status folder
_START, _END = "SessionStart", "SessionEnd"  # Claude Code's event names
_CLEAR = "clear"  # what Claude Code calls /clear, both as SessionEnd's reason and as SessionStart's source


def hand_over(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    """At a /clear's SessionEnd, files the ending id's running shells under the Claude process id."""
    pid, old = claude_pid(env), payload.get("session_id")
    if not (pid and _ends_by_clear(payload) and is_session_id(old)):
        return
    folder = store.child(old)
    forget_finished(folder)  # that transcript is never written again, so a notice in it is seen now or never
    store.child(_FOLDER).write(pid, {"session_id": old, "shells": own_shells(folder)})


def take_over(payload: dict, env: Mapping[str, str], store: StatusStore) -> Dict[str, dict]:
    """The shells a /clear handed to this session, by task id; the id they came from is noted for its builds. Every
    SessionStart drops its process's hand-over, so one left behind never reaches a later process that reuses the pid."""
    pid = claude_pid(env)
    if not pid or payload.get("hook_event_name") != _START:
        return {}
    handed = _pop(store.child(_FOLDER), pid)
    return _accept(payload, handed, store) if _is_accepted(payload, handed) else {}


def carry(shells: Mapping[str, dict], folder: StatusStore) -> None:
    for task_id, record in shells.items():
        with contextlib.suppress(ValueError):  # a task id the store cannot name is skipped; the hook must not fail
            folder.write(task_id, record)


def claude_pid(env: Mapping[str, str]) -> Optional[str]:
    """The id of the Claude process running this hook, as text."""
    pid = env.get(_PID_VAR, "")
    return pid if pid.isascii() and pid.isdigit() else None


def _ends_by_clear(payload: dict) -> bool:
    return payload.get("hook_event_name") == _END and payload.get("reason") == _CLEAR


def _pop(handovers: StatusStore, pid: str) -> Optional[dict]:
    handed = handovers.read(pid)
    handovers.delete(pid)
    return handed


def _is_accepted(payload: dict, handed) -> bool:
    """Whether a /clear started this session and the hand-over is whole and comes from another one."""
    if payload.get("source") != _CLEAR or not isinstance(handed, dict):
        return False
    return _follows(payload.get("session_id"), handed.get("session_id")) and _are_records(handed.get("shells"))


def _accept(payload: dict, handed: dict, store: StatusStore) -> Dict[str, dict]:
    remember_clear(store, payload["session_id"], handed["session_id"])  # with or without shells: builds are apart
    return _retargeted(handed["shells"], payload.get("transcript_path"))


def _follows(new, old) -> bool:
    return is_session_id(new) and is_session_id(old) and new != old


def _are_records(shells) -> bool:
    return isinstance(shells, dict) and all(isinstance(record, dict) for record in shells.values())


def _retargeted(shells: Dict[str, dict], transcript) -> Dict[str, dict]:
    """After /clear, Claude writes task end notices into the current transcript."""
    if not isinstance(transcript, str):
        return shells
    return {task_id: dict(record, transcript=transcript) for task_id, record in shells.items()}
