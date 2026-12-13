"""Small JSON state file for data admins change at runtime, plus lifetime stats.

    {"version": 1, "allowed_user_ids": [...], "blocked_user_ids": [...], "stats": {...}}

Writes are atomic (temp file + rename), so a crash never leaves a half-written file.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from stats import Stats

log = logging.getLogger(__name__)

VERSION = 1


class StateStore:
    def __init__(self, path: Path | str | None) -> None:
        """path=None keeps everything in memory (persistence disabled)."""
        self.path = Path(path) if path else None
        self.allowed: set[int] = set()
        self.blocked: set[int] = set()
        self.stats = Stats()
        self._last_saved: str | None = None

    def load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("top level is not an object")
        except (OSError, ValueError) as exc:
            backup = self.path.with_suffix(self.path.suffix + ".corrupt")
            log.error("Could not read %s (%s); moving it to %s and starting fresh", self.path, exc, backup)
            try:
                self.path.replace(backup)
            except OSError:
                pass
            return
        self.allowed = _ids(data.get("allowed_user_ids"))
        self.blocked = _ids(data.get("blocked_user_ids"))
        self.stats = Stats.from_dict(data.get("stats"))
        self._last_saved = self._serialize()
        log.info(
            "Loaded state: %d allowed, %d blocked, %d searches so far",
            len(self.allowed),
            len(self.blocked),
            self.stats.searches,
        )

    def _serialize(self) -> str:
        data: dict[str, Any] = {
            "version": VERSION,
            "allowed_user_ids": sorted(self.allowed),
            "blocked_user_ids": sorted(self.blocked),
            "stats": self.stats.to_dict(),
        }
        return json.dumps(data, indent=2)

    def save(self) -> bool:
        """Write the file if anything changed. Returns True if it wrote."""
        if self.path is None:
            return False
        payload = self._serialize()
        if payload == self._last_saved:
            return False
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".state-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._last_saved = payload
        return True


def _ids(value: Any) -> set[int]:
    if not isinstance(value, list):
        return set()
    return {v for v in value if isinstance(v, int) and not isinstance(v, bool) and v > 0}
