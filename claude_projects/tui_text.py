"""Text helpers for the terminal panel: column widths, truncation, and the same age and time formats as the Claude Code pane."""
from __future__ import annotations

import time
import unicodedata

ELLIPSIS = "…"


def display_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def clip(text: str, width: int) -> str:
    """Cuts text to fit width columns, ending in an ellipsis when it had to cut."""
    if width <= 0:
        return ""
    if display_width(text) <= width:
        return text
    kept, used = [], 0
    for char in text:
        used += display_width(char)
        if used > width - 1:
            break
        kept.append(char)
    return "".join(kept) + ELLIPSIS


def age(epoch_seconds: float, now: float) -> str:
    seconds = max(0.0, now - epoch_seconds)
    for size, unit in ((86400, "d"), (3600, "h"), (60, "m")):
        if seconds >= size:
            return f"{int(seconds // size)}{unit}"
    return "now"


def countdown(seconds: float) -> str:
    left = max(0, int(seconds))
    days, hours, minutes = left // 86400, left % 86400 // 3600, left % 3600 // 60
    return f"{days}d {hours}h" if days else f"{hours}h {minutes}m" if hours else f"{minutes}m"


def when(epoch_seconds: float) -> str:
    return time.strftime("%a %H:%M", time.localtime(epoch_seconds))
