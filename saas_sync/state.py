"""Sync state: the last cursor value per stream, saved as JSON."""
from __future__ import annotations

import json
import os
import threading
from pathlib import Path


class StateStore:
    """Thread-safe key/value store persisted to a JSON file.

    Writes go to a temp file first and are then renamed over the real file,
    so a crash mid-write never leaves corrupt state behind.
    """

    def __init__(self, path: str | os.PathLike[str] | None):
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self._data: dict[str, str] = {}
        if self.path and self.path.exists():
            self._data = json.loads(self.path.read_text(encoding="utf-8") or "{}")

    def get(self, key: str) -> str | None:
        with self._lock:
            return self._data.get(key)

    def set(self, key: str, value: str) -> None:
        with self._lock:
            self._data[key] = value
            self._save()

    def snapshot(self) -> dict[str, str]:
        with self._lock:
            return dict(self._data)

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(self._data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)
