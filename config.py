"""Application settings loaded from environment variables (.env supported)."""

from __future__ import annotations

import os
import re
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


def _id_set(name: str) -> frozenset[int]:
    """Parse a comma/space separated list of Telegram user IDs."""
    raw = os.getenv(name) or ""
    ids = set()
    for part in re.split(r"[\s,]+", raw.strip()):
        if not part:
            continue
        if not part.isdigit():
            raise ConfigError(f"{name} must be a comma-separated list of numeric user IDs, got {part!r}")
        ids.add(int(part))
    return frozenset(ids)


ACCESS_MODES = ("public", "private")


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
    webhook_url: str | None = None
    webhook_path: str = "/webhook"
    webhook_secret: str | None = field(default=None, repr=False)
    port: int = 8080
    admin_ids: frozenset[int] = frozenset()
    allowed_user_ids: frozenset[int] = frozenset()
    access_mode: str = "public"
    health_path: str | None = None
    admin_alerts: bool = True
    persistence: bool = True
    data_dir: str = "data"
    session_ttl: int = 86400

    @classmethod
    def from_env(cls, *, require_token: bool = True) -> Settings:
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

        webhook_url = (os.getenv("WEBHOOK_URL") or "").strip().rstrip("/") or None
        if webhook_url and not webhook_url.startswith("https://"):
            raise ConfigError("WEBHOOK_URL must be a public https:// URL")
        webhook_path = "/" + (os.getenv("WEBHOOK_PATH") or cls.webhook_path).strip("/")
        webhook_secret = os.getenv("WEBHOOK_SECRET") or None
        if webhook_secret and not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", webhook_secret):
            raise ConfigError("WEBHOOK_SECRET may only contain A-Z, a-z, 0-9, _ and - (max 256)")

        access_mode = (os.getenv("ACCESS_MODE") or cls.access_mode).strip().lower()
        if access_mode not in ACCESS_MODES:
            raise ConfigError(f"ACCESS_MODE must be one of {', '.join(ACCESS_MODES)}, got {access_mode!r}")
        admin_ids = _id_set("ADMIN_IDS")
        if access_mode == "private" and not admin_ids:
            raise ConfigError("ACCESS_MODE=private requires at least one ADMIN_IDS entry")
        health_path = (os.getenv("HEALTH_PATH") or "").strip() or None
        if health_path and not health_path.startswith("/"):
            health_path = "/" + health_path
        alerts_raw = (os.getenv("ADMIN_ALERTS") or "true").strip().lower()
        if alerts_raw not in ("true", "false", "1", "0", "yes", "no", "on", "off"):
            raise ConfigError(f"ADMIN_ALERTS must be true or false, got {alerts_raw!r}")

        persistence_raw = (os.getenv("PERSISTENCE") or "true").strip().lower()
        if persistence_raw not in ("true", "false", "1", "0", "yes", "no", "on", "off"):
            raise ConfigError(f"PERSISTENCE must be true or false, got {persistence_raw!r}")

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
            webhook_url=webhook_url,
            webhook_path=webhook_path,
            webhook_secret=webhook_secret,
            port=_int("PORT", cls.port),
            admin_ids=admin_ids,
            allowed_user_ids=_id_set("ALLOWED_USER_IDS"),
            access_mode=access_mode,
            health_path=health_path,
            admin_alerts=alerts_raw in ("true", "1", "yes", "on"),
            persistence=persistence_raw in ("true", "1", "yes", "on"),
            data_dir=(os.getenv("DATA_DIR") or cls.data_dir).strip(),
            session_ttl=_int("SESSION_TTL", cls.session_ttl, minimum=60),
        )

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.admin_ids

    def is_allowed(self, user_id: int | None) -> bool:
        if user_id is None:
            return False
        if self.access_mode == "public":
            return True
        return user_id in self.admin_ids or user_id in self.allowed_user_ids
