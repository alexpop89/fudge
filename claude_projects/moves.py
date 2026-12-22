"""Follows a conversation moved to Claude Code's background service.

Moving one makes a new conversation under a new id, which the old one's transcript names (`continued-in`, seen on
2.1.352 and 2.1.356). The old one's process stays in its tab, idle, showing the new one, and a move can be followed
by another. So the old conversation is the copy left behind wherever the new one is around too.
transcripts: get(session_id) -> (Conversation, mtime) or None.
"""
from __future__ import annotations

from typing import List, Set


def moved_to(session_id: str, transcripts) -> List[str]:
    """Every id the conversation went on as, oldest first. None when the links lead back to it: that says nothing
    about which is the copy left behind, and hiding every one of them would lose the conversation."""
    ids, found = [], transcripts.get(session_id)
    while found and found[0].continued_in not in ("", session_id, *ids):
        ids.append(found[0].continued_in)
        found = transcripts.get(ids[-1])
    return [] if ids and found and found[0].continued_in == session_id else ids


def moved_into(session_id: str, ids: Set[str], transcripts) -> bool:
    """Whether the conversation went on as one of `ids`."""
    return not ids.isdisjoint(moved_to(session_id, transcripts))
