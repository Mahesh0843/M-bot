"""Application settings loaded from environment variables (.env supported)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv


class ConfigError(Exception):
    """Raised when required settings are missing or invalid."""


def _int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {value}")
    return value


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw in (None, ""):
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc
    if value <= 0:
        raise ConfigError(f"{name} must be > 0, got {value}")
    return value


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(repr=False)
    api_base_url: str
    api_key: str | None = field(default=None, repr=False)
    provider: str = "api"
    search_path: str = "/search"
    links_path: str = "/links/{movie_id}"
    request_timeout: float = 15.0
    cache_ttl: int = 300
    results_per_page: int = 5
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, *, require_token: bool = True) -> "Settings":
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip()
        base = os.getenv("API_BASE_URL", "").strip().rstrip("/")
        missing = []
        if require_token and not token:
            missing.append("BOT_TOKEN")
        if not base:
            missing.append("API_BASE_URL")
        if missing:
            raise ConfigError(f"Missing required setting(s): {', '.join(missing)} (see .env.example)")
        if not base.startswith(("http://", "https://")):
            raise ConfigError("API_BASE_URL must start with http:// or https://")

        links_path = os.getenv("LINKS_PATH") or cls.links_path
        if "{movie_id}" not in links_path:
            raise ConfigError("LINKS_PATH must contain the {movie_id} placeholder")

        return cls(
            bot_token=token,
            api_base_url=base,
            api_key=os.getenv("API_KEY") or None,
            provider=(os.getenv("PROVIDER") or cls.provider).strip().lower(),
            search_path=os.getenv("SEARCH_PATH") or cls.search_path,
            links_path=links_path,
            request_timeout=_float("REQUEST_TIMEOUT", cls.request_timeout),
            cache_ttl=_int("CACHE_TTL", cls.cache_ttl, minimum=0),
            results_per_page=_int("RESULTS_PER_PAGE", cls.results_per_page),
            log_level=(os.getenv("LOG_LEVEL") or cls.log_level).upper(),
        )
