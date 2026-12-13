from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class BaseProvider(ABC):
    """Contract every media provider must implement.

    Add a new backend by subclassing this and swapping it in bot.py.
    """

    @abstractmethod
    async def search(self, query: str) -> list[dict[str, Any]]:
        """Return results shaped like [{"title": "Movie Name", "id": "123"}]."""

    @abstractmethod
    async def get_links(self, movie_id: str) -> list[dict[str, Any]]:
        """Return links shaped like [{"quality": "4K", "url": "https://..."}]."""

    async def close(self) -> None:
        """Release resources (sessions, connections). Optional override."""
