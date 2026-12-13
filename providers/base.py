from __future__ import annotations

from abc import ABC, abstractmethod

from models import HealthReport, Link, SearchResult


class ProviderError(Exception):
    """Raised when a provider's backend fails or returns unexpected data."""


class BaseProvider(ABC):
    """Contract every media provider must implement.

    To add a backend: subclass this in providers/<type>.py, register it in
    providers/__init__.py, and select it with PROVIDER=<type> (single provider)
    or PROVIDER_<NAME>_TYPE=<type> (multiple providers).
    """

    name: str = "provider"  # unique id, e.g. "main"
    label: str = "Provider"  # shown to users and admins

    @abstractmethod
    async def search(self, query: str) -> list[SearchResult]:
        """Return matching titles for a free-text query."""

    @abstractmethod
    async def get_links(self, movie_id: str) -> list[Link]:
        """Return available links for a title id."""

    async def health(self) -> HealthReport:
        """Check the backend. Override to perform a real check."""
        return HealthReport(ok=None, detail="This provider has no health check.")

    def members(self) -> list[BaseProvider]:
        """The concrete backends behind this provider (itself, unless it aggregates)."""
        return [self]

    def cache_size(self) -> int:
        """Number of cached entries, if the provider caches. Optional override."""
        return 0

    async def close(self) -> None:  # noqa: B027 - optional hook, intentionally not abstract
        """Release resources (sessions, connections). Optional override."""
