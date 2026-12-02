"""Reads the plan usage the Claude Code status line caches (~/.claude/.usage-cache.json) for the panel footer.

The status line fetches it from Anthropic every five minutes while a Claude session runs. The panel only reads the
file, so it makes no network calls and never touches the login token. Every field is treated as optional.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Iterator, List, NamedTuple, Optional, Tuple

DEFAULT_FILE = Path.home() / ".claude" / ".usage-cache.json"
WEEK = 7 * 86400
_MIN_ELAPSED = 0.05  # this early in a window, a burst of use forecasts nonsense


class _Window(NamedTuple):
    label: str
    seconds: int


_PLAN_WINDOWS = (("five_hour", _Window("5 hours", 5 * 3600)), ("seven_day", _Window("Week", WEEK)))


class UsageReader:
    def __init__(self, path: Path = DEFAULT_FILE):
        self._path = path

    def __call__(self) -> Optional[dict]:
        cache = _load(self._path)
        data, stamp = cache.get("data"), _number(cache.get("timestamp"))
        if not isinstance(data, dict) or stamp is None:
            return None
        as_of = stamp / 1000  # the status line writes milliseconds
        return {"as_of": as_of, "limits": [row for window, raw in _windows(data) if (row := _row(window, raw, as_of))]}


def _windows(data: dict) -> Iterator[Tuple[_Window, object]]:
    yield from ((window, data.get(key)) for key, window in _PLAN_WINDOWS)
    limits = data.get("limits") if isinstance(data.get("limits"), list) else []
    for limit in limits:  # per-model weekly limits, such as one for Fable, only while they apply
        if isinstance(limit, dict) and limit.get("kind") == "weekly_scoped" and limit.get("is_active") is True:
            yield _Window(f"{_model(limit)} week", WEEK), {"utilization": limit.get("percent"), "resets_at": limit.get("resets_at")}


def _model(limit: dict) -> str:
    scope = limit.get("scope") if isinstance(limit.get("scope"), dict) else {}
    model = scope.get("model") if isinstance(scope.get("model"), dict) else {}
    name = model.get("display_name")
    return name if isinstance(name, str) and name else "Model"


def _row(window: _Window, raw, as_of: float) -> Optional[dict]:
    raw = raw if isinstance(raw, dict) else {}
    percent, resets_at = _number(raw.get("utilization")), _epoch(raw.get("resets_at"))
    if percent is None or resets_at is None:
        return None
    row = {"label": window.label, "percent": percent, "resets_at": resets_at}
    return dict(row, runs_out_at=_runs_out_at(row, window.seconds, as_of))


def _runs_out_at(row: dict, length: int, as_of: float) -> Optional[float]:
    """When the limit runs out before its reset if use keeps its pace so far; None if it lasts or it's too early."""
    start = row["resets_at"] - length
    elapsed, used = (as_of - start) / length, row["percent"] / 100
    if not 0 < used < 1 or elapsed < _MIN_ELAPSED or used <= elapsed:
        return None
    return start + length * elapsed / used


def _epoch(text) -> Optional[float]:
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp() if isinstance(text, str) else None
    except ValueError:
        return None


def _number(value) -> Optional[float]:
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _load(path: Path) -> dict:
    try:
        cache = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return cache if isinstance(cache, dict) else {}
