"""Thin async client for TMDB API v3 with SQLite-backed caching and retries."""

import asyncio
import logging
from typing import Any

import httpx

from bot.models import MediaType, Title, TitleSummary
from bot.storage.db import Database

log = logging.getLogger(__name__)

BASE_URL = "https://api.themoviedb.org/3"
IMAGE_BASE = "https://image.tmdb.org/t/p/w500"

TTL_SEARCH = 3600
TTL_DETAILS = 24 * 3600
TTL_PROVIDERS = 12 * 3600
TTL_LISTS = 3 * 3600


class TMDBError(Exception):
    pass


def poster_url(path: str | None) -> str | None:
    return f"{IMAGE_BASE}{path}" if path else None


def _summary(item: dict, media_type: MediaType | None = None) -> TitleSummary | None:
    mt = media_type or item.get("media_type")
    if mt not in ("movie", "tv"):
        return None
    date = item.get("release_date") or item.get("first_air_date") or ""
    return TitleSummary(
        id=item["id"],
        media_type=mt,
        title=item.get("title") or item.get("name") or "Untitled",
        year=date[:4],
        rating=round(item.get("vote_average") or 0, 1),
        poster_path=item.get("poster_path"),
        overview=item.get("overview") or "",
    )


class TMDBClient:
    def __init__(
        self,
        api_key: str,
        db: Database | None = None,
        client: httpx.AsyncClient | None = None,
        retries: int = 3,
    ):
        self.api_key = api_key
        self.db = db
        self.retries = retries
        self.http = client or httpx.AsyncClient(base_url=BASE_URL, timeout=10)

    async def close(self) -> None:
        await self.http.aclose()

    async def _get(self, path: str, ttl: int, **params: Any) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        key = f"{path}?{sorted(params.items())}"
        if self.db:
            cached = await self.db.cache_get(key)
            if cached is not None:
                return cached

        params["api_key"] = self.api_key
        last_exc: Exception | None = None
        for attempt in range(self.retries):
            try:
                resp = await self.http.get(path, params=params)
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise TMDBError(f"TMDB {resp.status_code}")
                if resp.status_code == 404:
                    raise TMDBError("not found")
                resp.raise_for_status()
                data = resp.json()
                if self.db:
                    await self.db.cache_set(key, data, ttl)
                return data
            except TMDBError as e:
                if str(e) == "not found":
                    raise
                last_exc = e
            except httpx.HTTPError as e:
                last_exc = e
            await asyncio.sleep(0.5 * 2**attempt)
        log.warning("TMDB request failed: %s %s", path, last_exc)
        raise TMDBError(str(last_exc))

    async def search(self, query: str, page: int = 1, lang: str = "en") -> tuple[list[TitleSummary], int]:
        data = await self._get(
            "/search/multi", TTL_SEARCH, query=query, page=page,
            include_adult="false", language=lang,
        )
        results = [s for s in (_summary(i) for i in data.get("results", [])) if s]
        return results, data.get("total_pages", 1)

    async def details(self, media_type: MediaType, tmdb_id: int, lang: str = "en") -> Title:
        data = await self._get(
            f"/{media_type}/{tmdb_id}", TTL_DETAILS,
            language=lang, append_to_response="credits",
        )
        base = _summary(data, media_type)
        runtime = data.get("runtime")
        if runtime is None and data.get("episode_run_time"):
            runtime = data["episode_run_time"][0]
        return Title(
            **base.model_dump(),
            runtime=runtime,
            genres=[g["name"] for g in data.get("genres", [])],
            cast=[c["name"] for c in data.get("credits", {}).get("cast", [])[:5]],
            tagline=data.get("tagline") or "",
            seasons=data.get("number_of_seasons"),
        )

    async def trailer_url(self, media_type: MediaType, tmdb_id: int) -> str | None:
        data = await self._get(f"/{media_type}/{tmdb_id}/videos", TTL_DETAILS)
        videos = [v for v in data.get("results", []) if v.get("site") == "YouTube"]
        videos.sort(key=lambda v: (v.get("type") != "Trailer", not v.get("official", False)))
        return f"https://www.youtube.com/watch?v={videos[0]['key']}" if videos else None

    async def watch_providers(self, media_type: MediaType, tmdb_id: int) -> dict:
        data = await self._get(f"/{media_type}/{tmdb_id}/watch/providers", TTL_PROVIDERS)
        return data.get("results", {})

    async def similar(self, media_type: MediaType, tmdb_id: int) -> list[TitleSummary]:
        data = await self._get(f"/{media_type}/{tmdb_id}/recommendations", TTL_LISTS)
        return [s for s in (_summary(i, media_type) for i in data.get("results", [])) if s]

    async def trending(self, window: str = "week") -> list[TitleSummary]:
        data = await self._get(f"/trending/all/{window}", TTL_LISTS)
        return [s for s in (_summary(i) for i in data.get("results", [])) if s]

    async def upcoming(self, region: str) -> list[TitleSummary]:
        data = await self._get("/movie/upcoming", TTL_LISTS, region=region)
        return [s for s in (_summary(i, "movie") for i in data.get("results", [])) if s]

    async def discover_by_language(self, original_language: str, region: str) -> list[TitleSummary]:
        data = await self._get(
            "/discover/movie", TTL_LISTS,
            with_original_language=original_language,
            sort_by="popularity.desc", region=region,
        )
        return [s for s in (_summary(i, "movie") for i in data.get("results", [])) if s]
