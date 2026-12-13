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
MAX_PROVIDERS = 10
_PROVIDER_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")


def _bool(name: str, default: bool) -> bool:
    raw = (os.getenv(name) or ("true" if default else "false")).strip().lower()
    if raw not in ("true", "false", "1", "0", "yes", "no", "on", "off"):
        raise ConfigError(f"{name} must be true or false, got {raw!r}")
    return raw in ("true", "1", "yes", "on")


def _base_url(name: str, value: str) -> str:
    value = value.strip().rstrip("/")
    if not value.startswith(("http://", "https://")):
        raise ConfigError(f"{name} must start with http:// or https://")
    return value


def _links_path(name: str, value: str) -> str:
    if "{movie_id}" not in value:
        raise ConfigError(f"{name} must contain the {{movie_id}} placeholder")
    return value


def _health_path(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    return value if value.startswith("/") else "/" + value


@dataclass(frozen=True)
class ProviderConfig:
    """Settings for one backend. Built from PROVIDER_<NAME>_* env vars,
    or from the single-provider settings (API_BASE_URL, ...) when PROVIDERS is unset."""

    name: str
    base_url: str
    type: str = "api"
    label: str = ""
    api_key: str | None = field(default=None, repr=False)
    search_path: str = "/search"
    links_path: str = "/links/{movie_id}"
    health_path: str | None = None
    timeout: float | None = None  # falls back to Settings.request_timeout

    @property
    def display_name(self) -> str:
        return self.label or self.name


def _provider_from_env(name: str, default_timeout: float) -> ProviderConfig:
    prefix = f"PROVIDER_{name.upper()}_"

    def env(key: str) -> str | None:
        return os.getenv(prefix + key) or None

    base = env("BASE_URL")
    if not base:
        raise ConfigError(f"Missing {prefix}BASE_URL for provider {name!r}")
    return ProviderConfig(
        name=name,
        base_url=_base_url(prefix + "BASE_URL", base),
        type=(env("TYPE") or "api").strip().lower(),
        label=(env("LABEL") or name.replace("_", " ").title()).strip(),
        api_key=env("API_KEY"),
        search_path=env("SEARCH_PATH") or ProviderConfig.search_path,
        links_path=_links_path(prefix + "LINKS_PATH", env("LINKS_PATH") or ProviderConfig.links_path),
        health_path=_health_path(env("HEALTH_PATH")),
        timeout=_float(prefix + "TIMEOUT", default_timeout),
    )


def _providers_from_env(default_timeout: float) -> tuple[ProviderConfig, ...]:
    raw = os.getenv("PROVIDERS") or ""
    names = [n.strip().lower() for n in re.split(r"[\s,]+", raw) if n.strip()]
    if not names:
        return ()
    for n in names:
        if not _PROVIDER_NAME.fullmatch(n):
            raise ConfigError(
                f"Invalid provider name {n!r} in PROVIDERS (use a-z, 0-9, _; start with a letter)"
            )
    if len(set(names)) != len(names):
        raise ConfigError("PROVIDERS contains duplicate names")
    if len(names) > MAX_PROVIDERS:
        raise ConfigError(f"At most {MAX_PROVIDERS} providers are supported")
    return tuple(_provider_from_env(n, default_timeout) for n in names)


@dataclass(frozen=True)
class Settings:
    bot_token: str = field(repr=False)
    api_base_url: str = ""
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
    providers: tuple[ProviderConfig, ...] = ()
    aggregate_timeout: float = 20.0
    breaker_threshold: int = 3
    breaker_cooldown: int = 60
    log_format: str = "text"
    monitor_port: int = 0  # 0 disables the monitoring HTTP server
    monitor_host: str = "127.0.0.1"
    metrics_token: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls, *, require_token: bool = True) -> Settings:
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip()
        request_timeout = _float("REQUEST_TIMEOUT", cls.request_timeout)
        providers = _providers_from_env(request_timeout)
        base = os.getenv("API_BASE_URL", "").strip()
        missing = []
        if require_token and not token:
            missing.append("BOT_TOKEN")
        if not base and not providers:
            missing.append("API_BASE_URL (or PROVIDERS)")
        if missing:
            raise ConfigError(f"Missing required setting(s): {', '.join(missing)} (see .env.example)")
        if base:
            base = _base_url("API_BASE_URL", base)

        links_path = _links_path("LINKS_PATH", os.getenv("LINKS_PATH") or cls.links_path)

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
        health_path = _health_path(os.getenv("HEALTH_PATH"))
        log_format = (os.getenv("LOG_FORMAT") or cls.log_format).strip().lower()
        if log_format not in ("text", "json"):
            raise ConfigError(f"LOG_FORMAT must be text or json, got {log_format!r}")
        monitor_port = _int("MONITOR_PORT", cls.monitor_port, minimum=0)
        if monitor_port > 65535:
            raise ConfigError("MONITOR_PORT must be <= 65535")
        if monitor_port and webhook_url and monitor_port == _int("PORT", cls.port):
            raise ConfigError("MONITOR_PORT must differ from PORT in webhook mode")

        return cls(
            bot_token=token,
            api_base_url=base,
            api_key=os.getenv("API_KEY") or None,
            provider=(os.getenv("PROVIDER") or cls.provider).strip().lower(),
            search_path=os.getenv("SEARCH_PATH") or cls.search_path,
            links_path=links_path,
            request_timeout=request_timeout,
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
            admin_alerts=_bool("ADMIN_ALERTS", True),
            persistence=_bool("PERSISTENCE", True),
            data_dir=(os.getenv("DATA_DIR") or cls.data_dir).strip(),
            session_ttl=_int("SESSION_TTL", cls.session_ttl, minimum=60),
            providers=providers,
            aggregate_timeout=_float("AGGREGATE_TIMEOUT", cls.aggregate_timeout),
            breaker_threshold=_int("BREAKER_THRESHOLD", cls.breaker_threshold),
            breaker_cooldown=_int("BREAKER_COOLDOWN", cls.breaker_cooldown),
            log_format=log_format,
            monitor_port=monitor_port,
            monitor_host=(os.getenv("MONITOR_HOST") or cls.monitor_host).strip(),
            metrics_token=os.getenv("METRICS_TOKEN") or None,
        )

    def provider_configs(self) -> tuple[ProviderConfig, ...]:
        """Configured providers; falls back to the single-provider settings."""
        if self.providers:
            return self.providers
        if not self.api_base_url:
            raise ConfigError("No provider configured: set API_BASE_URL or PROVIDERS")
        return (
            ProviderConfig(
                name="default",
                base_url=self.api_base_url,
                type=self.provider,
                label="API",
                api_key=self.api_key,
                search_path=self.search_path,
                links_path=self.links_path,
                health_path=self.health_path,
                timeout=self.request_timeout,
            ),
        )

    def is_admin(self, user_id: int | None) -> bool:
        return user_id is not None and user_id in self.admin_ids

    def is_allowed(self, user_id: int | None) -> bool:
        if user_id is None:
            return False
        if self.access_mode == "public":
            return True
        return user_id in self.admin_ids or user_id in self.allowed_user_ids
