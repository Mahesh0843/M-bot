"""Usage counters. Lifetime totals are persisted via storage.StateStore."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

_COUNTERS = ("updates", "searches", "empty_searches", "link_lookups", "provider_errors", "denied", "errors")


@dataclass
class Stats:
    started_at: float = field(default_factory=time.time)  # this process
    since: float = field(default_factory=time.time)  # first ever start (persisted)
    updates: int = 0
    searches: int = 0
    empty_searches: int = 0
    link_lookups: int = 0
    provider_errors: int = 0
    denied: int = 0
    errors: int = 0
    users: set[int] = field(default_factory=set)
    denied_users: set[int] = field(default_factory=set)

    def uptime(self) -> str:
        seconds = int(time.time() - self.started_at)
        days, rem = divmod(seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, secs = divmod(rem, 60)
        parts = [f"{days}d"] if days else []
        parts += [f"{hours}h"] if days or hours else []
        parts += [f"{minutes}m", f"{secs}s"]
        return " ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {name: getattr(self, name) for name in _COUNTERS}
        data["since"] = self.since
        data["users"] = sorted(self.users)
        data["denied_users"] = sorted(self.denied_users)
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> Stats:
        stats = cls()
        if not data:
            return stats
        for name in _COUNTERS:
            value = data.get(name)
            if isinstance(value, int) and value >= 0:
                setattr(stats, name, value)
        if isinstance(data.get("since"), (int, float)):
            stats.since = float(data["since"])
        stats.users = {int(u) for u in data.get("users", []) if isinstance(u, int)}
        stats.denied_users = {int(u) for u in data.get("denied_users", []) if isinstance(u, int)}
        return stats
