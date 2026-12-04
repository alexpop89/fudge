"""Reads one Claude Code transcript (~/.claude/projects/<folder>/<session>.jsonl) for the Older conversations list.

These are Claude Code's internal files, not a public API, so every field is treated as optional.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Iterable, List, Optional

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_TITLE_KEYS = {"custom-title": "customTitle", "ai-title": "aiTitle"}
_USER_MARK, _TITLE_MARKS = '"type":"user"', ('"type":"custom-title"', '"type":"ai-title"')
_PROMPT_CHARS, _TITLE_CHARS, UNTITLED = 200, 80, "Untitled conversation"


@dataclass(frozen=True)
class Conversation:
    session_id: str
    cwd: str
    title: str
    prompt: str
    named: bool = False  # it has a custom title, from the user or from /rename
    ai_title: str = ""  # the title Claude writes for the terminal tab, set once near the start


def is_session_id(text) -> bool:
    return isinstance(text, str) and _ID.fullmatch(text) is not None


def read_conversation(path) -> Optional[Conversation]:
    """None for an unreadable file or anything but an interactive CLI conversation."""
    try:
        with open(path, encoding="utf-8", errors="replace") as lines:
            scan = _Scan.of(lines)
    except OSError:
        return None
    return scan.conversation(os.path.splitext(os.path.basename(path))[0])


def read_conversation_fast(path, limit: int = 2 << 20, head: int = 256 << 10, tail: int = 1 << 20) -> Optional[Conversation]:
    """Like read_conversation, but a transcript over `limit` bytes is read at its two ends only: the first prompt
    sits near the start and Claude keeps re-writing the latest titles near the end. A title given long ago in a
    file that grew a lot since can be missed; open sessions take their names from Claude's registry instead."""
    try:
        size = os.path.getsize(path)
        if size <= limit:
            return read_conversation(path)
        with open(path, "rb") as handle:
            start, _ = handle.read(head), handle.seek(size - tail)
            end = handle.read()
    except OSError:
        return None
    lines = start.decode("utf-8", "replace").splitlines()[:-1] + end.decode("utf-8", "replace").splitlines()[1:]
    return _Scan.of(lines).conversation(os.path.splitext(os.path.basename(path))[0])


def user_prompts(path) -> List[str]:
    """Every prompt the user typed, in order (each cut to 200 characters); empty for an unreadable file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as lines:
            records = [record for record in (_record(line, True) for line in lines) if record]
    except OSError:
        return []
    return [text for text in (_prompt_of(record) for record in records if record.get("type") == "user") if text]


class _Scan:
    def __init__(self):
        self.user, self.prompt, self.titles = None, "", {}

    @classmethod
    def of(cls, lines: Iterable[str]) -> "_Scan":
        scan = cls()
        for line in lines:
            record = _record(line, scan.wants_user())
            if record is not None and not scan.take(record):
                break
        return scan

    def wants_user(self) -> bool:
        return not self.prompt

    def take(self, record: dict) -> bool:
        """False once the file can no longer be a conversation we list."""
        kind = record.get("type")
        if kind in _TITLE_KEYS:
            self.titles[kind] = _text(record.get(_TITLE_KEYS[kind])) or self.titles.get(kind, "")
            return True
        return kind != "user" or self._take_user(record)

    def _take_user(self, record: dict) -> bool:
        if self.user is None:
            self.user = record
            if not _listable(record):
                return False
        self.prompt = self.prompt or _prompt_of(record)
        return True

    def conversation(self, session_id: str) -> Optional[Conversation]:
        if self.user is None or not _listable(self.user):
            return None
        title = self.titles.get("custom-title") or self.titles.get("ai-title") or self.prompt[:_TITLE_CHARS]
        named, ai_title = bool(self.titles.get("custom-title")), self.titles.get("ai-title", "")
        return Conversation(session_id, self.user["cwd"], title.strip() or UNTITLED, self.prompt, named, ai_title)


def _record(line: str, wants_user: bool) -> Optional[dict]:
    if not (any(mark in line for mark in _TITLE_MARKS) or (wants_user and _USER_MARK in line)):
        return None
    try:
        record = json.loads(line)
    except (ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def _listable(user: dict) -> bool:
    cwd = user.get("cwd")
    return user.get("entrypoint") == "cli" and isinstance(cwd, str) and os.path.isabs(cwd)


def _prompt_of(record: dict) -> str:
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    text = "" if record.get("isMeta") else _first_text(content)
    return "" if text.startswith("<") else text[:_PROMPT_CHARS]


def _first_text(content) -> str:
    blocks = content if isinstance(content, list) else [{"type": "text", "text": content}]
    return next((" ".join(text.split()) for text in map(_block_text, blocks) if text), "")


def _block_text(block) -> str:
    ok = isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
    return block["text"] if ok else ""


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""
