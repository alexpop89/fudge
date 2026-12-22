"""Follows a conversation moved to Claude Code's background service.

Moving one makes a new conversation under a new id. While the old one's process lives, parked in its tab, Claude's
registry names the background session that tab shows (claude_registry.parked_on). Where the old conversation is closed
or looked up later, only its transcript says where it went (`continued-in`, seen on 2.1.352 and 2.1.356), and a move
can be followed by another.
transcripts: get(session_id) -> (Conversation, mtime) or None.
"""
from __future__ import annotations

import json
import os
from typing import Collection, List, Optional, Set

from .claude_registry import is_conversation
from .transcripts import is_session_id, tail_lines

_LINKS = ("continued-in", "user", "assistant")  # the link a move writes, and the two that mean work went on here


def moved_at_end(path: str) -> str:
    """The id an ending conversation went on as, "" when it was not moved, or has said something since: one resumed by
    hand after a move keeps its own work. Only the transcript's end is read."""
    new = _last_link(path).get("continuedInSessionId")
    return new if is_session_id(new) else ""


def _last_link(path: str) -> dict:
    """The latest record of the _LINKS kinds, {} for none."""
    try:
        lines = tail_lines(path)
    except (OSError, ValueError):
        return {}
    return next((record for record in map(_record, reversed(lines)) if record.get("type") in _LINKS), {})


def _record(line: bytes) -> dict:
    """{} for a half-written or unreadable line."""
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return {}
    return record if isinstance(record, dict) else {}


def moved_to(session_id: str, transcripts) -> List[str]:
    """Every id the conversation went on as, oldest first. None when the links lead back to it: that says nothing
    about which is the copy left behind, and hiding every one of them would lose the conversation."""
    ids, found = [], transcripts.get(session_id)
    while found and found[0].continued_in not in ("", session_id, *ids):
        ids.append(found[0].continued_in)
        found = transcripts.get(ids[-1])
    return [] if ids and found and found[0].continued_in == session_id else ids


def beside(transcript: str, session_id: str) -> str:
    """Where Claude files the transcript of what a moved conversation went on as: in the same folder."""
    return os.path.join(os.path.dirname(transcript), f"{session_id}.jsonl")


def went_on_as(session_id: str, ids: Collection[str], transcripts) -> str:
    """The latest of `ids` the conversation went on as, "" when it went on as none of them."""
    return next((one for one in reversed(moved_to(session_id, transcripts)) if one in ids), "")


class FollowingRegistry:
    """Claude's registry read as the terminals show it: a process parked in its tab reads as the background
    conversation the tab shows. registry: ClaudeRegistry."""

    def __init__(self, registry):
        self._registry = registry

    def entry_for_pid(self, pid: Optional[int]) -> dict:
        entry = self._registry.entry_for_pid(pid)
        return self._registry.parked_on(entry) or entry

    def entry_for_job(self, job: str) -> dict:
        return self._registry.entry_for_job(job)

    def live_session_ids(self) -> Set[str]:
        return self._registry.live_session_ids()

    def left_behind(self, conversation: str) -> List[str]:
        """The open conversations whose process is parked on this one."""
        return [entry["sessionId"] for _, entry in self._registry.live_entries()
                if is_conversation(entry) and self._registry.parked_on(entry).get("sessionId") == conversation]
