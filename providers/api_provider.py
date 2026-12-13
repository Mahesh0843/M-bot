from __future__ import annotations

import logging
import os
from typing import Any

import aiohttp

from providers.base import BaseProvider

log = logging.getLogger(__name__)


class ProviderError(Exception):
    """Raised when the external API fails or returns unexpected data."""


class ApiProvider(BaseProvider):
    """Provider backed by a generic REST API at API_BASE_URL.

    Expected endpoints (adjust SEARCH_PATH / LINKS_PATH to match your service):
      GET {base}/search?query=<text>  -> [{"title": "...", "id": "123"}]
      GET {base}/links/<id>           -> [{"quality": "4K", "url": "https://..."}]
    """

    SEARCH_PATH = "/search"
    LINKS_PATH = "/links/{movie_id}"

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 15.0,
    ) -> None:
        base = base_url or os.getenv("API_BASE_URL", "")
        if not base:
            raise ValueError("API_BASE_URL is not set")
        self.base_url = base.rstrip("/")
        self.api_key = api_key or os.getenv("API_KEY")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            headers = {"Accept": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._session = aiohttp.ClientSession(
                timeout=self._timeout, headers=headers
            )
        return self._session

    async def _get_json(self, path: str, params: dict[str, str] | None = None) -> list[dict[str, Any]]:
        url = f"{self.base_url}{path}"
        try:
            async with self._get_session().get(url, params=params) as resp:
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as exc:
            log.warning("API request to %s failed: %s", url, exc)
            raise ProviderError(str(exc)) from exc
        if not isinstance(data, list):
            raise ProviderError("Unexpected API response: expected a JSON list")
        return data

    async def search(self, query: str) -> list[dict[str, Any]]:
        results = await self._get_json(self.SEARCH_PATH, {"query": query})
        return [r for r in results if isinstance(r, dict) and "id" in r and "title" in r]

    async def get_links(self, movie_id: str) -> list[dict[str, Any]]:
        links = await self._get_json(self.LINKS_PATH.format(movie_id=movie_id))
        return [l for l in links if isinstance(l, dict) and l.get("url")]

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
