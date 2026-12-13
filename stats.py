"""In-memory usage counters (reset on restart)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class Stats:
    started_at: float = field(default_factory=time.time)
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
