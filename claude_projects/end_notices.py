"""Reads the end notices Claude Code writes into a transcript, ~/.claude/projects/<folder>/<session>.jsonl.

Claude writes one when a background task finishes, fails or is stopped, also while the session idles with no turn
running. These are Claude's internal lines, not a public API, so every field is treated as optional.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Dict, List, NamedTuple, Optional, Tuple

from .moves import beside
from .status_store import StatusStore
from .subagents import is_shell, records_in
from .transcripts import TAIL_BYTES

_QUEUE_MARK, _TASK_ID, _STATUS = b'"type":"queue-operation"', re.compile(r"<task-id>([^<]+)</task-id>"), re.compile(r"<status>([^<]*)")
_AGENT_ENDS, _COMPLETED = frozenset({"killed", "failed"}), "completed"  # a parked agent gets the second for its wait


class Notice(NamedTuple):
    status: str
    at: Optional[float]  # epoch seconds; None when the line has no time or one that does not read


def forget_finished(*folders: StatusStore, shown: str = "") -> None:
    """Deletes the shell and agent records whose task Claude's transcript says has ended: nothing else tells a panel
    that a shell ended while the session idles, because no turn ends, whatever other shell still runs. An agent's end
    is told as _ended says.
    It deletes, not hides, so a row cannot come back once its notice has left the part of the transcript read.
    Each distinct transcript is read once, and none when the folders hold no record that names one.
    shown: the conversation a parked process shows. A shell it started before the move ends in that one's transcript."""
    named = [(folder, task_id, record, path) for folder in folders for task_id, record in _naming_a_transcript(folder)
             for path in _judged_by(record["transcript"], shown)]
    notices = {path: last_notices(path) for path in {path for *_, path in named}}
    for folder, task_id, record, path in named:
        if _ended(record, notices[path].get(task_id)):
            folder.delete(task_id)


def _naming_a_transcript(folder: StatusStore) -> List[Tuple[str, dict]]:
    """(task id, record) of each record that names a transcript."""
    return [(task_id, record) for task_id, record in records_in(folder).items() if isinstance(record.get("transcript"), str)]


def _judged_by(transcript: str, shown: str) -> List[str]:
    """The transcripts that can say a task ended: the one it was started in, and the one that went on from it."""
    return [transcript, beside(transcript, shown)] if shown else [transcript]


def _ended(record: dict, notice: Optional[Notice]) -> bool:
    """A shell ends on any notice. An agent only on one newer than its record, since a stopped agent can be continued
    under the same id and the old notice stays in the transcript, and only on one of the kind _ends_an_agent names."""
    if notice is None:
        return False
    return is_shell(record) or (_ends_an_agent(record, notice.status) and _later(notice.at, record.get("updated")))


def _ends_an_agent(record: dict, status: str) -> bool:
    """Claude sends no SubagentStop for an agent that is stopped, fails or reaches its turn limit, so its notice ends the
    row: killed, failed or completed. Only a parked agent keeps its row on completed, which it gets for its wait; any
    other status ends nothing."""
    return status in _AGENT_ENDS or (status == _COMPLETED and record.get("parked") is not True)


def _later(at: Optional[float], updated) -> bool:
    return at is not None and isinstance(updated, (int, float)) and at > updated


def last_notices(path, tail: int = TAIL_BYTES) -> Dict[str, Notice]:
    """The last end notice of each background task a transcript names, read from its last `tail` bytes. A task can be
    stopped, continued and end again, and the notice that counts is the latest. Whatever does not read as a notice is
    skipped and an unreadable file names nothing."""
    try:
        lines = _tail_lines(path, tail)
    except (OSError, ValueError, TypeError):
        return {}
    return dict(filter(None, map(_notice, lines)))


def _tail_lines(path, tail: int) -> List[bytes]:
    with open(path, "rb") as handle:
        start = max(0, os.fstat(handle.fileno()).st_size - tail)
        handle.seek(start)
        return handle.read(tail).split(b"\n")[1 if start else 0:]  # a cut-off first line is not a whole record


def _notice(line: bytes) -> Optional[Tuple[str, Notice]]:
    record = _enqueued(line)
    if record is None:
        return None
    task, status = _TASK_ID.search(record["content"]), _STATUS.search(record["content"])
    return (task.group(1), Notice(status.group(1), _epoch(record.get("timestamp")))) if task and status else None


def _enqueued(line: bytes) -> Optional[dict]:
    """One half-written line must not blank every notice, so a line that fails to parse is skipped."""
    try:
        record = json.loads(line) if _QUEUE_MARK in line else None
    except (ValueError, RecursionError):
        return None
    queued = isinstance(record, dict) and record.get("operation") == "enqueue" and isinstance(record.get("content"), str)
    return record if queued else None


def _epoch(stamp) -> Optional[float]:
    """Times read like 2026-12-24T23:06:20.499Z, which datetime.fromisoformat takes only from Python 3.11 on, and the
    hook runs on the system's 3.9. A time without a zone is not read as the local one."""
    try:
        when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        return when.timestamp() if when.tzinfo else None
    except (AttributeError, ValueError, OverflowError):
        return None
