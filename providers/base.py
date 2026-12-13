from __future__ import annotations

from abc import ABC, abstractmethod

from models import HealthReport, Link, SearchResult


class ProviderError(Exception):
    """Raised when a provider's backend fails or returns unexpected data."""


class BaseProvider(ABC):
    """Contract every media provider must implement.

    To add a backend: subclass this in providers/<name>.py and register it
    in providers/__init__.py. Select it with PROVIDER=<name>.
    """

    @abstractmethod
    async def search(self, query: str) -> list[SearchResult]:
        """Return matching titles for a free-text query."""

    @abstractmethod
    async def get_links(self, movie_id: str) -> list[Link]:
        """Return available links for a title id."""

    async def health(self) -> HealthReport:
        """Check the backend. Override to perform a real check."""
        return HealthReport(ok=None, detail="This provider has no health check.")

    def cache_size(self) -> int:
        """Number of cached entries, if the provider caches. Optional override."""
        return 0

    async def close(self) -> None:  # noqa: B027 - optional hook, intentionally not abstract
        """Release resources (sessions, connections). Optional override."""
