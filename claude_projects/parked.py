"""Parked conversations: Fudge ended their process, and they stay in Finished until opened or marked seen."""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Dict, List, Set, Tuple

from .events import CLOSED
from .pins import _CLOSED_ORDER  # parked rows sit where the other closed rows of a project do
from .session_details import Details
from .status_store import StatusStore, default_dir
from .transcripts import is_session_id

DEFAULT_DIR = default_dir(os.environ).parent / "parked"


class ParkStore:
    """One small record per parked conversation. seen: last_seen(conversation_id) -> epoch seconds."""

    def __init__(self, directory: Path, seen):
        self._store, self._seen = StatusStore(directory), seen

    def mark(self, conversation_id: str, details: Details) -> None:
        record = {"since": details.since, "name": details.name, "project_dir": details.project_dir}
        self._store.write(conversation_id, record)

    def unseen(self) -> Dict[str, dict]:
        """The records still to be seen, by conversation. A seen or malformed one is deleted."""
        records = {name: record for name, record in self._store.records().items() if is_session_id(name)}
        unseen = {name: record for name, record in records.items() if self._is_unseen(name, record)}
        for name in records.keys() - unseen.keys():
            self._store.delete(name)
        return unseen

    def _is_unseen(self, conversation_id: str, record) -> bool:
        return _well_formed(record) and self._seen.last_seen(conversation_id) < record["since"]


class ParkedConversations:
    """PinnedConversations with the parked rows in front, behind the two methods ViewBuilder uses.
    pinned: PinnedConversations. parked: ParkStore. resolver: root_for(directory) -> project root."""

    def __init__(self, pinned, parked, resolver):
        self._pinned, self._parked, self._resolver = pinned, parked, resolver

    def is_pinned(self, conversation_id: str) -> bool:
        return self._pinned.is_pinned(conversation_id)

    def closed(self, live: Set[str]) -> List[Tuple[str, dict]]:
        """(project root, row) for each parked conversation, newest first, then each pinned one that isn't open."""
        records = self._parked.unseen()
        shown = sorted(records.keys() - live, key=lambda name: -records[name]["since"])
        rows = [self._row(order, name, records[name]) for order, name in enumerate(shown)]
        return rows + self._pinned.closed(set(live) | set(shown))

    def _row(self, order: int, conversation_id: str, record: dict) -> Tuple[str, dict]:
        row = {"id": conversation_id, "conversation": conversation_id, "name": record["name"], "status": CLOSED,
               "parked": True, "pinned": self.is_pinned(conversation_id), "since": record["since"],
               "updated": int(record["since"]), "shortcut": "", "order": _CLOSED_ORDER + order, "agents": []}
        return self._resolver.root_for(record["project_dir"]), row


def _well_formed(record) -> bool:
    if not isinstance(record, dict) or not all(isinstance(record.get(key), str) for key in ("name", "project_dir")):
        return False
    since = record.get("since")  # json reads Infinity too, which is no time
    return isinstance(since, (int, float)) and not isinstance(since, bool) and since < math.inf
