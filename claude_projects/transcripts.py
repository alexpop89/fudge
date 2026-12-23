"""Reads Claude Code transcripts (~/.claude/projects/<folder>/<session>.jsonl): Older conversations, background task ends.

These are Claude Code's internal files, not a public API, so every field is treated as optional.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Iterable, List, Optional, Set, Tuple

_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_QUEUE_MARK, _TASK_ID = b'"type":"queue-operation"', re.compile(r"<task-id>([^<]+)</task-id>")
_LATEST_KEYS = {"custom-title": "customTitle", "ai-title": "aiTitle", "continued-in": "continuedInSessionId"}  # the last of each wins
_USER_MARK, _LATEST_MARKS, _CWD_MARK = '"type":"user"', tuple(f'"type":"{kind}"' for kind in _LATEST_KEYS), '"cwd":'
_SAID = {"user": _USER_MARK, "assistant": '"type":"assistant"'}  # one of these after a move: the conversation was used again
_NOT_ALNUM = re.compile(r"[^A-Za-z0-9]")  # how Claude Code turns the folder it was started in into a transcript folder name
_PROMPT_CHARS, _TITLE_CHARS, UNTITLED = 200, 80, "Untitled conversation"
_TAIL_BYTES = 1 << 20  # how much of a transcript's end is read: Claude re-writes titles and task end notices there, and the file grows without bound


@dataclass(frozen=True)
class Conversation:
    session_id: str
    cwd: str  # the folder Claude was started in, where resuming it belongs
    title: str
    prompt: str
    named: bool = False  # it has a custom title, from the user or from /rename
    ai_title: str = ""  # the title Claude writes for the terminal tab, set once near the start
    continued_in: str = ""  # the id it went on as, once moved to Claude Code's background service and not used since


def is_session_id(text) -> bool:
    return isinstance(text, str) and _ID.fullmatch(text) is not None


def read_conversation(path) -> Optional[Conversation]:
    """None for an unreadable file or anything but an interactive CLI conversation."""
    try:
        with open(path, encoding="utf-8", errors="replace") as lines:
            scan = _Scan.of(lines)
    except OSError:
        return None
    return scan.conversation(*_named(path))


def read_conversation_fast(path, limit: int = 2 << 20, head: int = 256 << 10, tail: int = _TAIL_BYTES) -> Optional[Conversation]:
    """Like read_conversation, but a transcript over `limit` bytes is read at its two ends only: the first prompt near the
    start, the latest titles and a move near the end. An old title can be missed; open sessions are named by the registry."""
    try:
        size = os.path.getsize(path)
        if size <= limit:
            return read_conversation(path)
        with open(path, "rb") as handle:
            start, _ = handle.read(head), handle.seek(size - tail)
            end = handle.read()
    except (OSError, ValueError):  # a path the hook was handed may not even be one
        return None
    lines = start.decode("utf-8", "replace").splitlines()[:-1] + end.decode("utf-8", "replace").splitlines()[1:]
    return _Scan.of(lines).conversation(*_named(path))


def ended_tasks(path, tail: int = _TAIL_BYTES) -> Set[str]:
    """The ids of the background tasks Claude's end notices name, read from the last `tail` bytes of a transcript.
    Claude writes one when a task finishes, fails or is stopped, also while the session idles with no turn running.
    These are internal lines, so whatever does not read as a notice is skipped and an unreadable file names nothing."""
    try:
        lines = _tail_lines(path, tail)
    except (OSError, ValueError, TypeError):
        return set()
    return {task for task in map(_ended_task, lines) if task}


def _tail_lines(path, tail: int = _TAIL_BYTES) -> List[bytes]:
    with open(path, "rb") as handle:
        start = max(0, os.fstat(handle.fileno()).st_size - tail)
        handle.seek(start)
        return handle.read(tail).split(b"\n")[1 if start else 0:]  # a cut-off first line is not a whole record


def _ended_task(line: bytes) -> Optional[str]:
    """One half-written line must not blank every notice, so a line that fails to parse is skipped."""
    try:
        record = json.loads(line) if _QUEUE_MARK in line else None
    except (ValueError, RecursionError):
        return None
    content = record.get("content") if isinstance(record, dict) and record.get("operation") == "enqueue" else None
    found = _TASK_ID.search(content) if isinstance(content, str) and "<status>" in content else None
    return found.group(1) if found else None


def _named(path) -> Tuple[str, str]:
    """The session id and the name of the folder Claude filed it under: <folder>/<session id>.jsonl."""
    return os.path.splitext(os.path.basename(path))[0], os.path.basename(os.path.dirname(path))


def user_prompts(path) -> List[str]:
    """Every prompt the user typed, in order (each cut to 200 characters); empty for an unreadable file."""
    try:
        with open(path, encoding="utf-8", errors="replace") as lines:
            records = [record for record in (_record(line, (_USER_MARK,)) for line in lines) if record]
    except OSError:
        return []
    return [text for text in (_prompt_of(record) for record in records if record.get("type") == "user") if text]


class _Scan:
    def __init__(self):
        self.user, self.prompt, self.latest, self.last = None, "", {}, ""

    @classmethod
    def of(cls, lines: Iterable[str]) -> "_Scan":
        scan = cls()
        for line in lines:
            scan.last = line if _CWD_MARK in line else scan.last
            record = _record(line, scan.marks())
            if record is not None and not scan.take(record):
                break
        return scan

    def marks(self) -> Tuple[str, ...]:  # a line without one of these isn't worth parsing
        if self.latest.get("continued-in"):
            return (*_LATEST_MARKS, *_SAID.values())
        return _LATEST_MARKS if self.prompt else (*_LATEST_MARKS, _USER_MARK)

    def take(self, record: dict) -> bool:
        """False once the file can no longer be a conversation we list."""
        kind = _text(record.get("type"))
        if kind in _LATEST_KEYS:
            self.latest[kind] = _text(record.get(_LATEST_KEYS[kind])) or self.latest.get(kind, "")
            return True
        if kind in _SAID:
            self.latest.pop("continued-in", None)
        return kind != "user" or self._take_user(record)

    def _take_user(self, record: dict) -> bool:
        if self.user is None:
            self.user = record
            if not _listable(record):
                return False
        self.prompt = self.prompt or _prompt_of(record)
        return True

    def conversation(self, session_id: str, folder: str) -> Optional[Conversation]:
        if self.user is None or not _listable(self.user):
            return None
        title = (self.latest.get("custom-title") or self.latest.get("ai-title") or self.prompt[:_TITLE_CHARS]).strip() or UNTITLED
        named, ai_title, moved = bool(self.latest.get("custom-title")), self.latest.get("ai-title", ""), self.latest.get("continued-in")
        return Conversation(session_id, self._started_in(folder), title, self.prompt, named, ai_title, moved if is_session_id(moved) else "")

    def _started_in(self, folder: str) -> str:
        """Records carry the shell's folder, which moves below the one Claude was started in, and the transcript's
        folder is named after that start folder: so it is the latest record's folder, or the first prompt's, or one
        above either, that matches. A conversation moved to another project matches through its newest folder.
        The first prompt's folder when nothing matches (Claude shortens very long folder names) or the match is gone
        (a worktree removed since), so resuming it still has somewhere to start."""
        cwds = [cwd for cwd in (_cwd_of(self.last), self.user["cwd"]) if cwd]
        found = (str(path) for cwd in cwds for path in (PurePath(cwd), *PurePath(cwd).parents))
        return next((path for path in found if _NOT_ALNUM.sub("-", path) == folder and os.path.isdir(path)), self.user["cwd"])


def _record(line: str, marks: Tuple[str, ...]) -> Optional[dict]:
    try:
        record = json.loads(line) if any(mark in line for mark in marks) else None
    except (ValueError, RecursionError):
        return None
    return record if isinstance(record, dict) else None


def _cwd_of(line: str) -> Optional[str]:
    cwd = (_record(line, (_CWD_MARK,)) or {}).get("cwd")
    return cwd if isinstance(cwd, str) and os.path.isabs(cwd) else None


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
