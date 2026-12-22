"""Follows a conversation moved to Claude Code's background service.

Moving one makes a new conversation under a new id, which the old one's transcript names (`continued-in`, seen on
2.1.352 and 2.1.356). The old one's process stays in its tab, idle, showing the new one, and a move can be followed
by another. So the old conversation is the copy left behind wherever the new one is around too.
transcripts: get(session_id) -> (Conversation, mtime) or None.
"""
from __future__ import annotations

from typing import Collection, Dict, List, Optional, Set

from .claude_registry import is_conversation
from .transcripts import is_session_id


def moved_to(session_id: str, transcripts) -> List[str]:
    """Every id the conversation went on as, oldest first. None when the links lead back to it: that says nothing
    about which is the copy left behind, and hiding every one of them would lose the conversation."""
    ids, found = [], transcripts.get(session_id)
    while found and found[0].continued_in not in ("", session_id, *ids):
        ids.append(found[0].continued_in)
        found = transcripts.get(ids[-1])
    return [] if ids and found and found[0].continued_in == session_id else ids


def went_on_as(session_id: str, ids: Collection[str], transcripts) -> str:
    """The latest of `ids` the conversation went on as, "" when it went on as none of them."""
    return next((one for one in reversed(moved_to(session_id, transcripts)) if one in ids), "")


class FollowingRegistry:
    """Claude's registry read as the terminals show it: the process a move left in its tab shows what its conversation
    went on as, so it reads as that one while that one is open.
    registry: ClaudeRegistry."""

    def __init__(self, registry, transcripts):
        self._registry, self._transcripts = registry, transcripts

    def entry_for_pid(self, pid: Optional[int]) -> dict:
        return self._followed(self._registry.entry_for_pid(pid))

    def entry_for_job(self, job: str) -> dict:
        return self._followed(self._registry.entry_for_job(job))

    def live_session_ids(self) -> Set[str]:
        return self._registry.live_session_ids()

    def left_behind(self, conversation: str) -> List[str]:
        """The open conversations that were moved on to this one."""
        return [one for one in self._open() if conversation in moved_to(one, self._transcripts)]

    def _followed(self, entry: dict) -> dict:
        session_id = entry.get("sessionId")
        if not (is_session_id(session_id) and moved_to(session_id, self._transcripts)):
            return entry  # the usual case, which needs no look at the other sessions
        opened = self._open()
        return opened.get(went_on_as(session_id, opened, self._transcripts), entry)

    def _open(self) -> Dict[str, dict]:
        entries = (entry for _, entry in self._registry.live_entries())
        return {entry["sessionId"]: entry for entry in entries if is_conversation(entry)}
