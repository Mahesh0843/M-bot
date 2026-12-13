from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

import aiohttp

from config import Settings
from models import Link, SearchResult
from providers.base import BaseProvider, ProviderError

log = logging.getLogger(__name__)


class ApiProvider(BaseProvider):
    """Provider backed by a generic REST API at API_BASE_URL.

    Default endpoints (override with SEARCH_PATH / LINKS_PATH):
      GET {base}/search?query=<text>  -> [{"title": "...", "id": "123"}]
      GET {base}/links/{movie_id}     -> [{"quality": "4K", "url": "https://..."}]
    """

    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.api_base_url.rstrip("/")
        self.search_path = settings.search_path
        self.links_path = settings.links_path
        self.api_key = settings.api_key
        self._timeout = aiohttp.ClientTimeout(total=settings.request_timeout)
        self._session: aiohttp.ClientSession | None = None

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            headers = {"Accept": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._session = aiohttp.ClientSession(timeout=self._timeout, headers=headers)
        return self._session

    async def _get_json(self, path: str, params: dict[str, str] | None = None) -> list[Any]:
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

    async def search(self, query: str) -> list[SearchResult]:
        raw = await self._get_json(self.search_path, {"query": query})
        return parse_results(raw)

    async def get_links(self, movie_id: str) -> list[Link]:
        path = self.links_path.format(movie_id=quote(str(movie_id), safe=""))
        raw = await self._get_json(path)
        return parse_links(raw)

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()


def parse_results(raw: list[Any]) -> list[SearchResult]:
    out: list[SearchResult] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        rid, title = item.get("id"), item.get("title")
        if rid in (None, "") or not title:
            continue
        out.append(SearchResult(id=str(rid), title=str(title).strip()))
    return out


def parse_links(raw: list[Any]) -> list[Link]:
    out: list[Link] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.lower().startswith(("http://", "https://")):
            continue  # Telegram rejects URL buttons with other schemes
        quality = str(item.get("quality") or "Link").strip() or "Link"
        out.append(Link(quality=quality, url=url))
    return out
