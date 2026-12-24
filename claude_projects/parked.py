"""Parked conversations: Fudge ended their process, and they stay listed until the conversation is opened again."""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .events import CLOSED
from .pins import _CLOSED_ORDER  # parked rows sit where the other closed rows of a project do
from .session_details import Details
from .status_store import StatusStore, default_dir
from .transcripts import is_session_id

DEFAULT_DIR = default_dir(os.environ).parent / "parked"


class ParkStore:
    """One small record per parked conversation."""

    def __init__(self, directory: Path):
        self._store = StatusStore(directory)

    def mark(self, conversation_id: str, details: Details, pid: int) -> None:
        record = {"since": details.since, "name": details.name, "project_dir": details.project_dir, "pid": pid}
        self._store.write(conversation_id, record)

    def all(self) -> Dict[str, dict]:
        """Every well-formed record, by conversation. A malformed one is deleted."""
        records = {name: record for name, record in self._store.records().items() if is_session_id(name)}
        good = {name: record for name, record in records.items() if _well_formed(record)}
        for name in records.keys() - good.keys():
            self._store.delete(name)
        return good

    def forget_reopened(self, snapshots) -> None:
        """Deletes the record of each conversation that one of these open sessions (session_id, pid) has again,
        in a process other than the one Fudge asked to close."""
        records = self.all()
        for snapshot in snapshots:
            if snapshot.session_id in records and records[snapshot.session_id]["pid"] != snapshot.pid:
                self._store.delete(snapshot.session_id)

    def forget(self, conversation_id: str) -> None:
        self._store.delete(conversation_id)


def cli_unpark(conversation_id: str, parked: Optional[ParkStore] = None) -> int:
    """`fudge --unpark <id>`, which the Claude Code pane runs when you press a parked row's ✕. Only Fudge's own record
    goes: the conversation is then listed like any other closed one."""
    if not is_session_id(conversation_id):
        print("usage: fudge --unpark <conversation id>", file=sys.stderr)
        return 1
    (parked or ParkStore(DEFAULT_DIR)).forget(conversation_id)
    return 0


class ParkedConversations:
    """PinnedConversations with the parked rows in front, behind the two methods ViewBuilder uses.
    pinned: PinnedConversations. parked: ParkStore. resolver: root_for(directory) -> project root."""

    def __init__(self, pinned, parked, resolver):
        self._pinned, self._parked, self._resolver = pinned, parked, resolver

    def is_pinned(self, conversation_id: str) -> bool:
        return self._pinned.is_pinned(conversation_id)

    def closed(self, live: Set[str]) -> List[Tuple[str, dict]]:
        """(project root, row) for each parked conversation, newest first, then each pinned one that isn't open."""
        records = self._parked.all()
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
    since, pid = record.get("since"), record.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool):
        return False
    # json reads Infinity too, which is no time
    return isinstance(since, (int, float)) and not isinstance(since, bool) and since < math.inf
