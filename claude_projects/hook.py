"""Translates one Claude Code hook invocation into a status store update."""
from __future__ import annotations

import json
import os
import sys
from typing import Mapping, Optional

from .events import END, status_for
from .status_store import StatusStore, default_dir
from .subagents import track


def iterm_session_guid(env: Mapping[str, str]) -> Optional[str]:
    """ITERM_SESSION_ID looks like 'w1t5p0:GUID'; the GUID is what the iTerm2 API uses."""
    _, separator, guid = env.get("ITERM_SESSION_ID", "").partition(":")
    return guid if separator and guid else None


def handle(payload: dict, env: Mapping[str, str], store: StatusStore) -> None:
    guid = iterm_session_guid(env)
    if guid is None:
        return
    _update_status(store, guid, _status_record(payload, env))
    track(payload, store.child(guid))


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
    return {"status": status, "project_dir": project_dir, "claude_session_id": payload.get("session_id", "")}


def main() -> None:
    """Never fails the Claude turn: any problem is swallowed and the hook exits 0 silently."""
    try:
        handle(json.load(sys.stdin), os.environ, StatusStore(default_dir(os.environ)))
    except Exception:  # noqa: BLE001 - a status panel must never break Claude
        pass
