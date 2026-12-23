"""Lists Claude sessions from iTerm2's Python API.

Duck-typed against iterm2.App, so it imports nothing from iterm2 and tests can use fakes.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import List, Mapping, Optional

from .view_model import SessionSnapshot

_VARIABLES = ("processTitle", "commandLine", "autoName", "name", "path", "jobPid")
_LEADING_GLYPHS = re.compile(r"^[^\w\s]+(\s+|$)")
_CLAUDE_SUFFIX = re.compile(r"\s*\(claude\)$")


class ItermSessionSource:
    def __init__(self, app):
        self._app = app

    async def snapshots(self) -> List[SessionSnapshot]:
        pending = [self._snapshot(session, index) for window in self._app.windows
                   for index, tab in enumerate(window.tabs) for session in tab.sessions]
        return [snapshot for snapshot in await asyncio.gather(*pending) if snapshot]

    async def _snapshot(self, session, tab_index: int) -> Optional[SessionSnapshot]:
        try:
            values = dict(zip(_VARIABLES, await asyncio.gather(*map(session.async_get_variable, _VARIABLES))))
        except Exception:  # noqa: BLE001 - a session closing mid-poll must not break the panel
            logging.debug("Skipping session %s", getattr(session, "session_id", "?"), exc_info=True)
            return None
        return _to_snapshot(session.session_id, values, tab_index) if is_claude(values) else None


def _to_snapshot(session_id: str, values: Mapping[str, object], tab_index: int) -> SessionSnapshot:
    name = clean_name(values.get("autoName") or values.get("name") or "")
    pid, attached = as_pid(values.get("jobPid")), attached_job(values.get("commandLine"))
    return SessionSnapshot(session_id, name, values.get("path") or "", tab_shortcut(tab_index), pid, attached)


def is_claude(values: Mapping[str, object]) -> bool:
    if values.get("processTitle") == "claude":
        return True
    command = str(values.get("commandLine") or "").split()
    return bool(command) and os.path.basename(command[0]) == "claude"


def attached_job(command_line: object) -> str:
    """X in `claude attach X`: that process has no session of its own, it shows a background one."""
    words = str(command_line or "").split()
    attaching = len(words) == 3 and words[1] == "attach" and os.path.basename(words[0]) == "claude"
    # shortcut: `claude attach` also takes a name, and a tab attached by name isn't matched; look names up if that's used
    return words[2] if attaching else ""


def as_pid(value: object) -> Optional[int]:
    """iTerm2 reports jobPid as an int; accept digit strings too, reject everything else."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    text = str(value)
    return int(text) if text.isdigit() and int(text) > 0 else None


def clean_name(raw: str) -> str:
    """Drops Claude's spinner glyph ('✳ fix bug') and iTerm2's job suffix ('fix bug (claude)')."""
    name = _CLAUDE_SUFFIX.sub("", _LEADING_GLYPHS.sub("", raw.strip()))
    return name or "Claude"


def tab_shortcut(tab_index: int) -> str:
    return f"⌘{tab_index + 1}" if tab_index < 9 else ""
