"""Follows a conversation moved to Claude Code's background service.

Moving one makes a new conversation under a new id. While the old one's process lives, parked in its tab, Claude's
registry names the background session that tab shows (claude_registry.parked_on). Where the old conversation is closed
or looked up later, only its transcript says where it went (`continued-in`, seen on 2.1.352 and 2.1.356), and a move
can be followed by another.
transcripts: get(session_id) -> (Conversation, mtime) or None.
"""
from __future__ import annotations

import os
from typing import Collection, List, Optional, Set

from .transcripts import read_conversation_fast


def moved_at_end(path: str) -> str:
    """The id an ending conversation went on as, "" when it was not moved, or has been used since: one resumed by hand
    after a move keeps its own work. Only the transcript's two ends are read."""
    found = read_conversation_fast(path)
    return found.continued_in if found else ""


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
        return self._registry.left_behind(conversation)
