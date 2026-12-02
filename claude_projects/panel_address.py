"""Remembers the panel server's port and URL token, so a restarted script keeps the address the open panel uses.

The token is what keeps other local pages out of the panel server, so the file is readable only by you.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Tuple
from urllib.parse import urlsplit

DEFAULT_FILE = Path.home() / ".cache" / "claude-projects" / "panel-address.json"
_TOKEN = re.compile(r"[A-Za-z0-9_-]{16,64}")


class PanelAddress:
    def __init__(self, path: Path = DEFAULT_FILE):
        self._path = Path(path)

    def load(self) -> Tuple[int, str]:
        """(port, token) from the last run, or (0, "") for a fresh random address."""
        try:
            saved = json.loads(self._path.read_text())
        except (OSError, ValueError):
            return 0, ""
        port, token = (saved.get("port"), saved.get("token")) if isinstance(saved, dict) else (None, None)
        return (port, token) if _valid(port, token) else (0, "")

    def save(self, url: str) -> None:
        parts = urlsplit(url)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=self._path.parent, suffix=".tmp")  # created readable only by you
        with os.fdopen(fd, "w") as handle:
            json.dump({"port": parts.port, "token": parts.path.strip("/")}, handle)
        os.replace(tmp_path, self._path)


def _valid(port, token) -> bool:
    port_ok = isinstance(port, int) and not isinstance(port, bool) and 1024 <= port <= 65535
    return port_ok and isinstance(token, str) and _TOKEN.fullmatch(token) is not None
