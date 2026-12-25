"""Keeps a conversation's background shells, subagents and builds listed when it takes a new id: at /clear, which keeps
its process, and at a move to Claude Code's background service, which starts another.

SessionEnd(clear) hands the old id's shells and agents over in cleared/<claude pid>.json and the SessionStart that
follows takes them: the process id is what the pair shares in any terminal. Agents keep running through a /clear, but
only Claude's registry says which still do, so only the ones it allows are taken; each leaves on the end that reaches
it under the new id (subagents.py, end_notices.py). A move stops agents, so follow_move carries a moved conversation's
shells alone. That conversation has started under its new id before the old process ends, so they go straight to it.
Either way its builds stay where they are filed (builds.py); the new id only takes note of the old one.
"""
from __future__ import annotations

import contextlib
from typing import Dict, Mapping, Optional

from .builds import remember_clear
from .end_notices import forget_finished
from .moves import beside, moved_at_end
from .pins import keep_pin
from .status_store import StatusStore
from .subagents import is_shell, own_shells, records_in
from .transcripts import is_session_id

_PID_VAR = "CLAUDE_PID"  # Claude Code 2.1.214 and later gives it to hook commands
_FOLDER = "cleared"  # in the status folder
_START, _END = "SessionStart", "SessionEnd"  # Claude Code's event names
_CLEAR = "clear"  # what Claude Code calls /clear, both as SessionEnd's reason and as SessionStart's source
ENTRY_KEY = "fudge_registry_entry"  # where hook.main puts Claude's registry entry for the process in the payload
_BUSY, _SHELL_ONLY = "busy", "shell"  # the registry statuses _runs reads


def hand_over(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    """At a /clear's SessionEnd, files the ending id's shells and agents under the Claude process id."""
    pid, old = claude_pid(env), payload.get("session_id")
    if not (pid and _ends_by_clear(payload) and is_session_id(old)):
        return
    folder = store.child(old)
    forget_finished(folder)  # that transcript is never written again, so a notice in it is seen now or never
    store.child(_FOLDER).write(pid, {"session_id": old, "records": records_in(folder)})


def follow_move(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    """At the SessionEnd of a conversation moved to the background, files its shells and builds under the id it went
    on as, and pins that id if the old one is pinned. It has started already, so they go straight into its folder."""
    transcript = payload.get("transcript_path")
    if payload.get("hook_event_name") != _END or not isinstance(transcript, str):
        return
    new = moved_at_end(transcript)
    if _follows(new, payload.get("session_id")):
        _hand_on(payload, new, store)
        keep_pin(env, payload["session_id"], new)


def _hand_on(payload: dict, new: str, store: StatusStore) -> None:
    old, heir = payload["session_id"], store.child(new)
    folder = store.child(old)
    forget_finished(folder)  # a notice from before the move is in the old transcript alone
    shells = {task_id: record for task_id, record in own_shells(folder).items() if heir.read(task_id) is None}
    carry(_retargeted(shells, beside(payload["transcript_path"], new)), heir)
    remember_clear(store, new, old)


def take_over(payload: dict, env: Mapping[str, str], store: StatusStore) -> Dict[str, dict]:
    """The shells, and the agents that can still run, a /clear handed to this session, by task id; the id they came
    from is noted for its builds. Every SessionStart drops its process's hand-over, so one left behind never reaches a
    later process that reuses the pid."""
    pid = claude_pid(env)
    if not pid or payload.get("hook_event_name") != _START:
        return {}
    handed = _pop(store.child(_FOLDER), pid)
    return _accept(payload, handed, store) if _is_accepted(payload, handed) else {}


def carry(records: Mapping[str, dict], folder: StatusStore) -> None:
    for task_id, record in records.items():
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
    return _follows(payload.get("session_id"), handed.get("session_id")) and _are_records(handed.get("records"))


def _accept(payload: dict, handed: dict, store: StatusStore) -> Dict[str, dict]:
    remember_clear(store, payload["session_id"], handed["session_id"])  # with or without records: builds are apart
    return _retargeted(_takeable(handed["records"], payload), payload.get("transcript_path"))


def _takeable(records: Dict[str, dict], payload: dict) -> Dict[str, dict]:
    """The shells, which their end notices judge, and the agents Claude's registry says can still run."""
    status = _registry_status(payload)
    return {task_id: record for task_id, record in records.items() if is_shell(record) or _runs(record, status)}


def _registry_status(payload: dict):
    """What the registry says of this process, or None when its entry is missing, not one or on another conversation."""
    entry = payload.get(ENTRY_KEY)
    return entry.get("status") if isinstance(entry, dict) and entry.get("sessionId") == payload.get("session_id") else None


def _runs(agent: dict, status) -> bool:
    """Busy: an agent works, so any may still run. Shell: only a parked agent, waiting on its command, may. Anything
    else, or the registry on another conversation, says none does."""
    return status == _BUSY or (status == _SHELL_ONLY and agent.get("parked") is True)


def _follows(new, old) -> bool:
    return is_session_id(new) and is_session_id(old) and new != old


def _are_records(records) -> bool:
    return isinstance(records, dict) and all(isinstance(record, dict) for record in records.values())


def _retargeted(records: Dict[str, dict], transcript) -> Dict[str, dict]:
    """After /clear or a move, Claude writes task end notices into the new id's transcript."""
    if not isinstance(transcript, str):
        return records
    return {task_id: dict(record, transcript=transcript) for task_id, record in records.items()}
