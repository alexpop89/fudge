"""What typing /rename into a terminal safely needs: a title that can't add keystrokes, and proof that
Claude's input box is empty, so the keystrokes cannot become an answer or part of a half-written message.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence

MAX_TITLE = 80
_UNPRINTABLE = re.compile(r"[\x00-\x1f\x7f-\x9f  ]")
_PROMPT, _RULE = "❯", "─"


class RenameRefused(Exception):
    """The title is empty once cleaned."""


def clean_title(raw: Optional[str]) -> str:
    title = " ".join(_UNPRINTABLE.sub(" ", raw or "").split())[:MAX_TITLE].strip()
    if not title:
        raise RenameRefused("The name can't be empty.")
    return title


def input_box_is_empty(lines: Sequence[str]) -> bool:
    """Claude's input box is a prompt line between two horizontal rules; idle means a bare prompt."""
    rows = [line.replace("\x00", " ").strip() for line in lines]
    prompts = [index for index, row in enumerate(rows) if row.startswith(_PROMPT)]
    if not prompts:
        return False
    last = prompts[-1]
    return rows[last] == _PROMPT and _is_rule(rows, last - 1) and _is_rule(rows, last + 1)


def _is_rule(rows: List[str], index: int) -> bool:
    row = rows[index] if 0 <= index < len(rows) else ""
    return row.startswith(_RULE) and row.count(_RULE) * 2 >= len(row)
