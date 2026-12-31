"""Groups Claude sessions into projects for the panel."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .events import BACKGROUND, CLOSED, DONE, IDLE, UNKNOWN, WAITING, WORKING
from .labels import ProjectLabels

_STATUS_RANK = {WAITING: 0, DONE: 1, WORKING: 2, BACKGROUND: 3, IDLE: 4, UNKNOWN: 5, CLOSED: 6}


@dataclass(frozen=True)
class SessionSnapshot:
    """What the terminal reports about one Claude session."""

    session_id: str
    name: str
    cwd: str
    pid: Optional[int] = None
    attached: str = ""  # the background session it is attached to, whose conversation it shows


class NoPins:
    """For a view of the open sessions alone, the iTerm2 script's: nothing it does with one needs pins, and listing the
    closed ones means reading their transcripts."""

    def is_pinned(self, conversation_id: str) -> bool:
        return False

    def closed(self, live) -> list:
        return []


class ViewBuilder:
    """details: details_for(snapshot) -> Details. resolver: root_for(directory) -> str.
    pinned: is_pinned(conversation_id), closed(live conversation ids) -> [(root, row)]."""

    def __init__(self, details, resolver, pinned=NoPins(), home: str = os.path.expanduser("~")):
        self._details, self._resolver, self._pinned, self._labels = details, resolver, pinned, ProjectLabels(home)

    def build(self, snapshots: Sequence[SessionSnapshot]) -> dict:
        groups: Dict[str, List[dict]] = {}
        live = [self._row(order, snapshot) for order, snapshot in enumerate(snapshots)]
        for root, row in live + self._pinned.closed({row["conversation"] for _, row in live}):
            groups.setdefault(root, []).append(row)
        projects = [self._project(root, rows) for root, rows in groups.items()]
        return {"projects": sorted(projects, key=_project_order)}

    def _row(self, order: int, snapshot: SessionSnapshot) -> Tuple[str, dict]:
        details = self._details.details_for(snapshot)
        row = {"id": snapshot.session_id, "name": details.name, "order": order}
        row.update(status=details.status, since=details.since, agents=list(details.agents),
                   conversation=details.conversation_id, pinned=self._pinned.is_pinned(details.conversation_id))
        return self._resolver.root_for(details.project_dir), row

    def _project(self, root: str, rows: List[dict]) -> dict:
        rows.sort(key=lambda row: (_STATUS_RANK.get(row["status"], len(_STATUS_RANK)), row["order"]))
        return {"key": root, "label": self._labels.label(root), "path": self._labels.tilde(root), "sessions": rows}


def _project_order(project: dict) -> Tuple[bool, str]:
    return project["label"] == "~", project["label"].lower()
