"""Merges what Claude's registry, the hook status files and the terminal each know about a session."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from .builds import running_builds
from .claude_registry import is_background, panel_status, user_name
from .end_notices import forget_finished
from .events import DONE, IDLE, UNKNOWN
from .subagents import own_shells, running_agents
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
    A background shell ends when the session's transcript records its end, and an agent when it records an end no
    SubagentStop reported (stopped, failed, a turn limit), so reading a session's details also forgets those that finished.
    registry: a FollowingRegistry, so a session reads as the conversation it shows.
    seen: last_seen(conversation_id) -> epoch seconds; idle since after that means done (finished, not seen yet)."""

    def __init__(self, store, registry, seen):
        self._store, self._registry, self._seen = store, registry, seen

    def details_for(self, snapshot) -> Details:
        entry = self._registry.entry_for_job(snapshot.attached) or self._registry.entry_for_pid(snapshot.pid)
        # a background conversation records under its id alone: a tab showing it holds another one's record
        recorded = _text(entry.get("sessionId")) if is_background(entry) else snapshot.session_id
        record = self._store.read(recorded) or {}
        status, since = _status(entry, record)
        conversation = _text(entry.get("sessionId")) or _text(record.get("claude_session_id"))
        status = DONE if self._finished(status, since, conversation) else status
        project_dir = _text(entry.get("cwd")) or record.get("project_dir") or snapshot.cwd
        agents = self._running(snapshot.session_id, conversation, is_background(entry))
        return Details(user_name(entry) or snapshot.name, status, project_dir, since, agents, conversation)

    def _running(self, session_id: str, conversation: str, background: bool) -> Tuple[dict, ...]:
        """The session's background work. The hook files each shell under the session's key and under its
        conversation's, and one that has ended is forgotten in both, so no panel shows it again.
        A background conversation's list holds its own work, and from the tab showing it and the open ones it was
        moved on from their shells alone: a move stops subagents and reports no stop (seen on 2.1.356)."""
        ids = self._filed_under(conversation, background)
        keys = [session_id, *(one for one in ids if one != session_id)]
        forget_finished(*map(self._store.child, keys), shown=conversation if len(ids) > 1 else "")
        whole = conversation if background else session_id  # the one folder whose subagents can still be running
        # only a background conversation has any of it outside the session's own folder
        rows = [row for key in (keys if background else keys[:1]) for row in _filed(self._store.child(key), key == whole)]
        return _oldest_first([*rows, *self._builds(ids)])

    def _filed_under(self, conversation: str, background: bool) -> List[str]:
        """The ids the conversation's work is filed under: its own, and those of the ones moved on to it, which only a
        background conversation has."""
        if not is_session_id(conversation):
            return []
        return [conversation, *(self._registry.left_behind(conversation) if background else [])]

    def _builds(self, ids: Sequence[str]) -> List[dict]:
        """Builds are filed under the conversation that launched them, so every panel finds them by that id."""
        return [row for one in ids for row in running_builds(self._store, one, self._registry.live_session_ids)]

    def _finished(self, status: str, since: Optional[float], conversation: str) -> bool:
        if not conversation:
            return False
        seen = self._seen.last_seen(conversation)  # whatever the status: the first ask notes it as seen then
        return status == IDLE and since is not None and since > seen


def _status(entry: dict, record: dict) -> Tuple[str, Optional[float]]:
    if panel_status(entry):
        return panel_status(entry), _seconds(entry.get("statusUpdatedAt"), scale=1000)
    return record.get("status") or UNKNOWN, _seconds(record.get("updated"))


def _filed(folder, agents: bool) -> List[dict]:
    """The folder's running work, or without `agents` its shells alone."""
    shells = {} if agents else own_shells(folder)
    return [row for row in running_agents(folder) if agents or row["id"] in shells]


def _oldest_first(rows: Sequence[dict]) -> Tuple[dict, ...]:
    """Each once: a shell is filed under its split and under its conversation."""
    return tuple(sorted({row["id"]: row for row in rows}.values(), key=lambda row: row["started"]))


def _seconds(value, scale: float = 1) -> Optional[float]:
    return value / scale if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _text(value) -> str:
    return value if isinstance(value, str) else ""
