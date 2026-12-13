from __future__ import annotations

import asyncio
import logging
import time
from typing import Any
from urllib.parse import quote

import aiohttp

from config import ProviderConfig, Settings
from models import HealthReport, Link, SearchResult
from providers.base import BaseProvider, ProviderError
from providers.cache import TTLCache

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})


class ApiProvider(BaseProvider):
    """Provider backed by a generic REST API at API_BASE_URL.

    Default endpoints (override with SEARCH_PATH / LINKS_PATH):
      GET {base}/search?query=<text>  -> [{"title": "...", "id": "123"}]
      GET {base}/links/{movie_id}     -> [{"quality": "4K", "url": "https://..."}]
    """

    max_attempts = 3
    backoff_base = 0.5  # seconds; doubles each retry

    def __init__(self, settings: Settings, config: ProviderConfig | None = None) -> None:
        config = config or settings.provider_configs()[0]
        self.name = config.name
        self.label = config.display_name
        self.base_url = config.base_url.rstrip("/")
        self.search_path = config.search_path
        self.links_path = config.links_path
        self.api_key = config.api_key
        self.health_path = config.health_path
        self.last_ok_at: float | None = None  # wall-clock time of last successful call
        self.last_error: str | None = None
        self.requests_ok = 0
        self.requests_failed = 0
        self.last_latency_ms: float | None = None
        self._timeout = aiohttp.ClientTimeout(total=config.timeout or settings.request_timeout)
        self._session: aiohttp.ClientSession | None = None
        self._search_cache: TTLCache[list[SearchResult]] = TTLCache(settings.cache_ttl)
        self._links_cache: TTLCache[list[Link]] = TTLCache(settings.cache_ttl)

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            headers = {"Accept": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._session = aiohttp.ClientSession(timeout=self._timeout, headers=headers)
        return self._session

    async def _get_json(self, path: str, params: dict[str, str] | None = None) -> list[Any]:
        started = time.perf_counter()
        try:
            data = await self._request_json(path, params)
        except ProviderError as exc:
            self.requests_failed += 1
            self.last_error = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {exc}"
            raise
        self.requests_ok += 1
        self.last_latency_ms = (time.perf_counter() - started) * 1000
        self.last_ok_at = time.time()
        return data

    async def _request_json(self, path: str, params: dict[str, str] | None = None) -> list[Any]:
        url = f"{self.base_url}{path}"
        last_error: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            started = time.perf_counter()
            try:
                async with self._get_session().get(url, params=params) as resp:
                    elapsed = (time.perf_counter() - started) * 1000
                    log.info("GET %s -> %s (%.0f ms, attempt %d)", path, resp.status, elapsed, attempt)
                    if resp.status in RETRY_STATUSES:
                        last_error = ProviderError(f"HTTP {resp.status}")
                    else:
                        resp.raise_for_status()
                        data = await resp.json(content_type=None)
                        if not isinstance(data, list):
                            raise ProviderError("Unexpected API response: expected a JSON list")
                        return data
            except aiohttp.ClientResponseError as exc:  # non-retryable 4xx
                raise ProviderError(f"HTTP {exc.status}") from exc
            except (aiohttp.ClientError, TimeoutError) as exc:
                log.warning("GET %s failed (attempt %d): %s", path, attempt, exc or type(exc).__name__)
                last_error = exc
            except ValueError as exc:  # invalid JSON
                raise ProviderError("API returned invalid JSON") from exc
            if attempt < self.max_attempts:
                await asyncio.sleep(self.backoff_base * 2 ** (attempt - 1))
        msg = f"API unavailable after {self.max_attempts} attempts: {last_error}"
        raise ProviderError(msg) from last_error

    async def search(self, query: str) -> list[SearchResult]:
        query = " ".join(query.split())

        async def fetch() -> list[SearchResult]:
            return parse_results(await self._get_json(self.search_path, {"query": query}))

        return await self._search_cache.get_or_set(query.casefold(), fetch)

    async def get_links(self, movie_id: str) -> list[Link]:
        path = self.links_path.format(movie_id=quote(str(movie_id), safe=""))

        async def fetch() -> list[Link]:
            return parse_links(await self._get_json(path))

        return await self._links_cache.get_or_set(str(movie_id), fetch)

    async def health(self) -> HealthReport:
        """GET HEALTH_PATH once (no retries, no cache). Without it, report recent call history."""
        if not self.health_path:
            if self.last_error is None and self.last_ok_at is not None:
                return HealthReport(ok=True, detail="Last API call succeeded (no HEALTH_PATH set).")
            if self.last_ok_at is None and self.last_error is None:
                return HealthReport(ok=None, detail="No API calls yet and no HEALTH_PATH set.")
            return HealthReport(ok=None, detail="No HEALTH_PATH set; see last success/error below.")
        started = time.perf_counter()
        try:
            async with self._get_session().get(f"{self.base_url}{self.health_path}") as resp:
                latency = (time.perf_counter() - started) * 1000
                ok = 200 <= resp.status < 300
                return HealthReport(
                    ok=ok, detail=f"GET {self.health_path} -> HTTP {resp.status}", latency_ms=latency
                )
        except (aiohttp.ClientError, TimeoutError) as exc:
            latency = (time.perf_counter() - started) * 1000
            return HealthReport(
                ok=False,
                detail=f"GET {self.health_path} failed: {exc or type(exc).__name__}",
                latency_ms=latency,
            )

    def cache_size(self) -> int:
        return len(self._search_cache) + len(self._links_cache)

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
