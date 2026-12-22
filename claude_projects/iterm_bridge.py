"""Lets the Claude Code pane and the terminal panel drive iTerm2 through the running iTerm2 panel: switch to a
session's tab, or open a closed conversation in a new tab. The panel's server does all of it; this only asks, over
localhost, and reads Claude Code's own files to find the tab a conversation was moved to the background from."""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NamedTuple, Optional, Tuple

from .claude_registry import DEFAULT_DIR as REGISTRY_DIR, ClaudeRegistry
from .history_index import DEFAULT_DIR as PROJECTS_DIR, DirectTranscripts
from .moves import moved_to
from .panel_address import PanelAddress

NOT_RUNNING = "The Fudge iTerm2 panel isn't running."
NOT_IN_ITERM = "That session isn't running in iTerm2, so Fudge can't switch to it."
GONE = "That session is no longer open."
_TIMEOUT = 5
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # localhost must never go through a proxy


class ClaudeFiles(NamedTuple):
    """Where Claude Code keeps its sessions and transcripts, as LocalPaths names them."""

    registry: Path = REGISTRY_DIR
    projects: Path = PROJECTS_DIR


def focus_session(claude_id: str, address: PanelAddress = PanelAddress(), files: ClaudeFiles = ClaudeFiles()) -> Optional[str]:
    """"" when iTerm2 switched to the session's tab (or opened one for a background conversation), else why not.
    None: a background conversation and no iTerm2 panel to type its command, so the caller hands that out. The panel
    knows which tab holds what."""
    status, state = _call(address, "GET", "state")
    tab = _tab_for(claude_id, state, files.projects)
    if tab:
        return "" if _call(address, "POST", "focus", {"id": tab})[0] == 204 else GONE
    if claude_id in ClaudeRegistry(files.registry).background():
        problem = open_conversation(claude_id, address)
        return None if problem == NOT_RUNNING else problem
    return NOT_IN_ITERM if status else NOT_RUNNING


def _tab_for(claude_id: str, state: dict, projects: Path) -> Optional[str]:
    """The tab that shows the conversation, else the one it was moved to the background from, which goes on showing
    it for as long as that process lives."""
    tabs = [(row.get("conversation") or "", row["id"]) for project in state.get("projects", [])
            for row in project.get("sessions", []) if row.get("status") != "closed"]
    own = next((tab for conversation, tab in tabs if conversation == claude_id), None)
    if own:
        return own
    transcripts = DirectTranscripts(projects)
    return next((tab for conversation, tab in tabs if claude_id in moved_to(conversation, transcripts)), None)


def open_conversation(conversation_id: str, address: PanelAddress = PanelAddress()) -> str:
    """"" when iTerm2 opened it in a new tab, else why not (NOT_RUNNING when there's no iTerm2 panel to ask)."""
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
    except (urllib.error.URLError, OSError):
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
    """Exit 2 when no iTerm2 panel is running, so the pane can fall back to copying the resume command."""
    problem = open_conversation(conversation_id)
    return 2 if problem == NOT_RUNNING else _report(problem)


def _report(problem: str) -> int:
    if problem:
        print(problem, file=sys.stderr)
    return 1 if problem else 0
