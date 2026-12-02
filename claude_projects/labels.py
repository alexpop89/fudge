"""How a project folder is named in the panel: its folder name, and its path with the home folder as ~."""
from __future__ import annotations

import os
from typing import Tuple


class ProjectLabels:
    def __init__(self, home: str = os.path.expanduser("~")):
        self._home = home.rstrip("/")

    def label(self, root: str) -> str:
        if not root:
            return "unknown directory"
        return "~" if root.rstrip("/") == self._home else os.path.basename(root.rstrip("/")) or root

    def tilde(self, path: str) -> str:
        if path.rstrip("/") == self._home or path.startswith(self._home + "/"):
            return "~" + path.rstrip("/")[len(self._home):]
        return path


class CwdLabeller:
    """resolver: has root_for(directory) -> str. Names a working directory by the project it belongs to."""

    def __init__(self, resolver, labels: ProjectLabels):
        self._resolver, self._labels = resolver, labels

    def describe(self, cwd: str) -> Tuple[str, str]:
        root = self._resolver.root_for(cwd)
        return self._labels.label(root), self._labels.tilde(root)
