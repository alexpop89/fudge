"""Lets the Claude Code pane and the terminal panel drive iTerm2 through the iTerm2 script, starting it first when
it has stopped: switch to a session's tab, or open a closed conversation in a new tab. The script's server does all of
it; this only asks, over localhost, and reads Claude Code's registry to know which conversations the background
service runs."""
from __future__ import annotations

import http.client
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

from .claude_registry import DEFAULT_DIR as REGISTRY_DIR, ClaudeRegistry
from .desktop import iterm_script_running, start_iterm_script
from .panel_address import PanelAddress

NOT_RUNNING = "The Fudge iTerm2 script isn't running."
NOT_IN_ITERM = "That session isn't running in iTerm2, so Fudge can't switch to it."
GONE = "That session is no longer open."
_TIMEOUT = 5
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost must never go through a proxy


def focus_session(claude_id: str, address: PanelAddress = PanelAddress(), registry: Path = REGISTRY_DIR) -> Optional[str]:
    """"" when iTerm2 switched to the session's tab (or opened one for a background conversation), else why not.
    None: a background conversation and no iTerm2 script to type its command, so the caller hands that out. The script
    knows which tab shows what."""
    _start_if_stopped(address)
    status, state = _call(address, "GET", "state")
    tab = next((row["id"] for project in state.get("projects", []) for row in project.get("sessions", [])
                if row.get("conversation") == claude_id and row.get("status") != "closed"), None)
    if tab:
        return "" if _call(address, "POST", "focus", {"id": tab})[0] == 204 else GONE
    if claude_id in ClaudeRegistry(registry).background():
        problem = _resume(claude_id, address)  # not `open_conversation`: one start a click
        return None if problem == NOT_RUNNING else problem
    return NOT_IN_ITERM if status else NOT_RUNNING


def open_conversation(conversation_id: str, address: PanelAddress = PanelAddress()) -> str:
    """"" when iTerm2 opened it in a new tab, else why not (NOT_RUNNING when there's no iTerm2 script to ask)."""
    _start_if_stopped(address)
    return _resume(conversation_id, address)


def _start_if_stopped(address: PanelAddress) -> None:
    """Looked at before anything is asked, never by asking again: a call with no answer may still have been heard."""
    if not iterm_script_running(address):
        start_iterm_script(address)


def _resume(conversation_id: str, address: PanelAddress) -> str:
    status, body = _call(address, "POST", "resume", {"id": conversation_id})
    if status in (200, 0):
        return "" if status else NOT_RUNNING
    return body.get("error") or "That conversation can't be opened."


def _call(address: PanelAddress, method: str, route: str, params: Optional[dict] = None) -> Tuple[int, dict]:
    port, token = address.load()
    if not port:
        return 0, {}
    query = f"?{urllib.parse.urlencode(params)}" if params else ""
    try:
        request = urllib.request.Request(f"http://127.0.0.1:{port}/{token}/{route}{query}", method=method)
        with _LOCAL.open(request, timeout=_TIMEOUT) as response:
            return response.status, _json(response.read())
    except urllib.error.HTTPError as error:
        return error.code, _json(error.read())
    except (urllib.error.URLError, OSError, http.client.HTTPException):  # the last: another program answers on the port
        return 0, {}


def _json(body: bytes) -> dict:
    try:
        parsed = json.loads(body or b"{}")
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def cli_focus(claude_id: str) -> int:
    """Exit 2 when only its command can show it, so the pane copies that."""
    problem = focus_session(claude_id)
    return 2 if problem is None else _report(problem)


def cli_open(conversation_id: str) -> int:
    """Exit 2 when no iTerm2 script is running, so the pane can fall back to copying the resume command."""
    problem = open_conversation(conversation_id)
    return 2 if problem == NOT_RUNNING else _report(problem)


def _report(problem: str) -> int:
    if problem:
        print(problem, file=sys.stderr)
    return 1 if problem else 0
