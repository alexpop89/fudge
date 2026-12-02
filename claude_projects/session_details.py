"""Merges what Claude's registry, the hook status files and the terminal each know about a session."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from .claude_registry import panel_status, user_name
from .events import UNKNOWN
from .subagents import running_agents


@dataclass(frozen=True)
class Details:
    name: str
    status: str
    project_dir: str
    since: Optional[float] = None  # when the status began, in epoch seconds
    agents: Tuple[dict, ...] = ()  # running subagents, oldest first
    conversation_id: str = ""  # the Claude conversation open in the session, when known


class DetailsLookup:
    """Claude's live registry wins; hook status files cover sessions the registry doesn't describe.
    done: status_for(session_id, status) turns idle into done for sessions you have not looked at yet."""

    def __init__(self, store, registry, done):
        self._store, self._registry, self._done = store, registry, done

    def details_for(self, snapshot) -> Details:
        entry = self._registry.entry_for_pid(snapshot.pid)
        record = self._store.read(snapshot.session_id) or {}
        status, since = _status(entry, record)
        status = self._done.status_for(snapshot.session_id, status)
        project_dir = _text(entry.get("cwd")) or record.get("project_dir") or snapshot.cwd
        agents = tuple(running_agents(self._store.child(snapshot.session_id)))
        conversation = _text(entry.get("sessionId")) or _text(record.get("claude_session_id"))
        return Details(user_name(entry) or snapshot.name, status, project_dir, since, agents, conversation)


def _status(entry: dict, record: dict) -> Tuple[str, Optional[float]]:
    if panel_status(entry):
        return panel_status(entry), _seconds(entry.get("statusUpdatedAt"), scale=1000)
    return record.get("status") or UNKNOWN, _seconds(record.get("updated"))


def _seconds(value, scale: float = 1) -> Optional[float]:
    return value / scale if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(value) -> str:
    return value if isinstance(value, str) else ""
