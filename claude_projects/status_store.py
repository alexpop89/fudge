"""Claude status files, one per iTerm2 session and one per conversation, shared by the hook and the panel."""
from __future__ import annotations

import contextlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Mapping, Optional

DEFAULT_DIR = Path.home() / ".cache" / "claude-projects" / "status"
DIR_ENV = "CLAUDE_PROJECTS_STATUS_DIR"
_SESSION_ID = re.compile(r"[A-Za-z0-9-]+")


def default_dir(env: Mapping[str, str]) -> Path:
    return Path(env[DIR_ENV]) if env.get(DIR_ENV) else DEFAULT_DIR


class StatusStore:
    """Stores one small JSON record per iTerm2 session GUID."""

    def __init__(self, directory: Path):
        self._dir = Path(directory)

    def write(self, session_guid: str, record: dict) -> None:
        target = self._path(session_guid)
        self._dir.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(dir=self._dir, suffix=".tmp")
        with os.fdopen(fd, "w") as handle:
            json.dump(dict(record, updated=time.time()), handle)
        os.replace(tmp_path, target)

    def read(self, session_guid: str) -> Optional[dict]:
        try:
            return _load(self._path(session_guid))
        except ValueError:
            return None

    def records(self) -> Dict[str, dict]:
        """Every readable record, keyed by the name it was written under."""
        return {path.stem: record for path in self._files() if (record := _load(path)) is not None}

    def clear(self) -> None:
        for path in self._files():
            path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            self._dir.rmdir()

    def child(self, name: str) -> "StatusStore":
        """A store in the folder <name>/, next to this store's <name>.json."""
        return StatusStore(self._path(name).with_suffix(""))

    def delete(self, session_guid: str) -> None:
        try:
            self._path(session_guid).unlink()
        except FileNotFoundError:
            pass

    def _path(self, session_guid: str) -> Path:
        if not _SESSION_ID.fullmatch(session_guid or ""):
            raise ValueError(f"invalid session id: {session_guid!r}")
        return self._dir / f"{session_guid}.json"

    def _files(self) -> List[Path]:
        return sorted(self._dir.glob("*.json"))


def _load(path: Path) -> Optional[dict]:
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return record if isinstance(record, dict) else None
