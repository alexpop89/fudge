"""Translates one Claude Code hook invocation into a status store update."""
from __future__ import annotations

import json
import os
import sys
from typing import List, Mapping, Optional

from .builds import name_launcher, track_build
from .claude_registry import ClaudeRegistry, is_background
from .clears import ENTRY_KEY, carry, claude_pid, follow_move, hand_over, take_over
from .events import END, status_for
from .status_store import StatusStore, default_dir
from .subagents import track
from .transcripts import is_session_id

_ATTENDED_VAR, _ITERM_VAR = "CLAUDE_CODE_SESSION_ATTENDED", "ITERM_SESSION_ID"


def iterm_session_guid(env: Mapping[str, str]) -> Optional[str]:
    """ITERM_SESSION_ID looks like 'w1t5p0:GUID'; the GUID is what the iTerm2 API uses."""
    _, separator, guid = env.get(_ITERM_VAR, "").partition(":")
    return guid if separator and guid else None


def background_env(env: Mapping[str, str], entry: dict) -> Mapping[str, str]:
    """env as the hook should read it, given the process's registry entry. A background conversation's hooks say
    unattended, as a `claude -p` run's do, though someone works in it, so that mark is dropped. It has no terminal
    split of its own either: an ITERM_SESSION_ID inherited from whatever started the service names another tab, so
    that goes too. Claude Code gives hooks no variable that says so (seen on 2.1.356); the entry does."""
    if not is_background(entry):
        return env
    return {name: value for name, value in env.items() if name not in (_ATTENDED_VAR, _ITERM_VAR)}


def handle(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    if not attended(env):
        track_build(payload, env, store)  # being listed under the session that launched it is all a headless run may do
        return
    hand_over(payload, env, store)  # first: a /clear's SessionEnd forgets the old id's shells and agents below
    follow_move(payload, env, store)  # and so does the SessionEnd of a conversation moved to the background
    _record_session(payload, env, store)
    name_launcher(payload, env)  # last: a failure here loses no status


def _record_session(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    carried = take_over(payload, env, store)
    record = _status_record(payload, env)
    for key in session_keys(payload, env):
        _update_status(store, key, record)
        track(payload, store.child(key))
    if carried:  # after the loop: SessionStart clears the folder first
        carry(carried, store.child(payload["session_id"]))


def attended(env: Mapping[str, str]) -> bool:
    """False for a `claude -p` run, which a hook or plugin may start inside a session's terminal: it inherits that
    split's ITERM_SESSION_ID, so recording it would overwrite the split's real session, and forget it when it exits.
    Claude Code set CLAUDE_CODE_SESSION_ATTENDED to 0 for each `claude -p` launched from a headless run's Bash, even
    one started with it set to 1 (seen on 2.1.353); a version that doesn't set it counts as attended. Such a run's only
    record is its build row under the session that launched it (builds.py)."""
    return env.get(_ATTENDED_VAR) != "0"


def session_keys(payload: dict, env: Mapping[str, str]) -> List[str]:
    """iTerm2's session id for the iTerm2 script, and Claude's own for the pane and the terminal panel, which see every
    terminal."""
    claude_id = payload.get("session_id")
    keys = [iterm_session_guid(env), claude_id if is_session_id(claude_id) else None]
    return [key for key in keys if key]


def _status_record(payload: dict, env: Mapping[str, str]):
    """None leaves the status alone, END forgets it, anything else is the new record."""
    status = status_for(payload)
    return status if status in (None, END) else _record(payload, env, status)


def _update_status(store: StatusStore, guid: str, record) -> None:
    if record == END:
        store.delete(guid)
    elif record is not None:
        store.write(guid, record)


def _record(payload: dict, env: Mapping[str, str], status: str) -> dict:
    project_dir = env.get("CLAUDE_PROJECT_DIR") or payload.get("cwd", "")
    return {"status": status, "project_dir": project_dir, "claude_session_id": payload.get("session_id", ""),
            "in_iterm": iterm_session_guid(env) is not None, **_scheduled(payload)}


def _scheduled(payload: dict) -> dict:
    """Whether a finished turn left anything scheduled, which only a Stop that lists its scheduled jobs can say.
    A record without the field means nobody knows, so parking must refuse it: never fill it in by default."""
    crons = payload.get("session_crons")
    if payload.get("hook_event_name") != "Stop" or not isinstance(crons, list):
        return {}
    return {"scheduled": bool(crons)}


def main() -> None:
    """Never fails the Claude turn: any problem is swallowed and the hook exits 0 silently. The registry entry is read
    once, for the env and for the payload, which carries it under ENTRY_KEY whatever stdin held there."""
    try:
        entry = ClaudeRegistry().entry_for_pid(int(claude_pid(os.environ) or 0))
        env = background_env(os.environ, entry)
        handle({**json.load(sys.stdin), ENTRY_KEY: entry}, env, StatusStore(default_dir(env)))
    except Exception:  # noqa: BLE001 - a status panel must never break Claude
        pass
