"""Merges what Claude's registry, the hook status files and the terminal each know about a session."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from .builds import running_builds
from .claude_registry import panel_status, user_name
from .events import DONE, IDLE, UNKNOWN
from .subagents import forget_finished, running_agents
from .transcripts import is_session_id


@dataclass(frozen=True)
class Details:
    name: str
    status: str
    project_dir: str
    since: Optional[float] = None  # when the status began, in epoch seconds
    agents: Tuple[dict, ...] = ()  # running subagents, the session's own background shells and its builds, oldest first
    conversation_id: str = ""  # the Claude conversation open in the session, when known


class DetailsLookup:
    """Claude's live registry wins; hook status files cover sessions the registry doesn't describe.
    A background shell ends when the session's transcript records its end, so reading a session's details also
    forgets its finished shells.
    seen: last_seen(conversation_id) -> epoch seconds; idle since after that means done (finished, not seen yet)."""

    def __init__(self, store, registry, seen):
        self._store, self._registry, self._seen = store, registry, seen

    def details_for(self, snapshot) -> Details:
        entry = self._registry.entry_for_job(snapshot.attached) or self._registry.entry_for_pid(snapshot.pid)
        record = self._store.read(snapshot.session_id) or {}
        status, since = _status(entry, record)
        conversation = _text(entry.get("sessionId")) or _text(record.get("claude_session_id"))
        status = DONE if self._finished(status, since, conversation) else status
        project_dir = _text(entry.get("cwd")) or record.get("project_dir") or snapshot.cwd
        agents = self._running(snapshot.session_id, conversation)
        return Details(user_name(entry) or snapshot.name, status, project_dir, since, agents, conversation)

    def _running(self, session_id: str, conversation: str) -> Tuple[dict, ...]:
        """The session's background work. The hook files each shell under the session's key and under its
        conversation's, and one that has ended is forgotten in both, so no panel shows it again.
        Builds are filed under the conversation that launched them, so every panel finds them by that id."""
        own = self._store.child(session_id)
        others = [self._store.child(conversation)] if is_session_id(conversation) and conversation != session_id else []
        forget_finished(own, *others)
        builds = running_builds(self._store, conversation, self._registry.live_session_ids)
        return tuple(sorted([*running_agents(own), *builds], key=lambda row: row["started"]))

    def _finished(self, status: str, since: Optional[float], conversation: str) -> bool:
        return status == IDLE and bool(conversation) and since is not None and since > self._seen.last_seen(conversation)


def _status(entry: dict, record: dict) -> Tuple[str, Optional[float]]:
    if panel_status(entry):
        return panel_status(entry), _seconds(entry.get("statusUpdatedAt"), scale=1000)
    return record.get("status") or UNKNOWN, _seconds(record.get("updated"))


def _seconds(value, scale: float = 1) -> Optional[float]:
    return value / scale if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(value) -> str:
    return value if isinstance(value, str) else ""
