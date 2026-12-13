"""Observability: logging setup (text/JSON, secret redaction) and a small HTTP
server with /healthz (liveness), /readyz (readiness) and /metrics (Prometheus).

The server runs inside the bot's event loop (aiohttp), so a /healthz answer
also proves the loop is not blocked.
"""

from __future__ import annotations

import hmac
import json
import logging
import time
from collections.abc import Iterable

from aiohttp import web

from version import __version__

log = logging.getLogger(__name__)

_STD_ATTRS = set(vars(logging.makeLogRecord({}))) | {"message", "asctime"}


# --- logging ----------------------------------------------------------------------


class RedactFilter(logging.Filter):
    """Replaces secrets (bot token, API keys) in log messages and tracebacks."""

    def __init__(self, secrets: Iterable[str | None]) -> None:
        super().__init__()
        self.secrets = sorted({s for s in secrets if s and len(s) >= 6}, key=len, reverse=True)

    def redact(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "***")
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        if self.secrets:
            record.msg = self.redact(record.getMessage())
            record.args = None
            if record.exc_info and not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            if record.exc_text:
                record.exc_text = self.redact(record.exc_text)
        return True


class JsonFormatter(logging.Formatter):
    """One JSON object per line: ts, level, logger, msg, plus any `extra=` fields."""

    def format(self, record: logging.LogRecord) -> str:
        data = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STD_ATTRS and not key.startswith("_"):
                data[key] = value if isinstance(value, (str, int, float, bool, type(None))) else repr(value)
        if record.exc_info and not record.exc_text:
            record.exc_text = self.formatException(record.exc_info)
        if record.exc_text:
            data["exc"] = record.exc_text
        return json.dumps(data, ensure_ascii=False)


def setup_logging(level: str, fmt: str, secrets: Iterable[str | None] = ()) -> None:
    handler = logging.StreamHandler()
    handler.addFilter(RedactFilter(secrets))
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s: %(message)s"))
    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(level)
    # httpx logs every Telegram API call at INFO (and the URL contains the bot token).
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


# --- status snapshot -----------------------------------------------------------------


def provider_snapshot(provider) -> list[dict]:
    """Per-member status used by /readyz and /metrics."""
    states = getattr(provider, "state", {})
    out = []
    for member in provider.members():
        state = states.get(member.name)
        out.append(
            {
                "name": member.name,
                "label": member.label,
                "in_rotation": state.in_rotation() if state else True,
                "requests_ok": getattr(member, "requests_ok", None),
                "requests_failed": getattr(member, "requests_failed", None),
                "last_latency_ms": (
                    state.last_latency_ms
                    if state and state.last_latency_ms is not None
                    else getattr(member, "last_latency_ms", None)
                ),
                "breaker_skipped": state.skipped if state else 0,
                "consecutive_failures": state.consecutive_failures if state else 0,
            }
        )
    return out


def readiness(app) -> tuple[bool, dict]:
    providers = provider_snapshot(app.bot_data["provider"])
    in_rotation = sum(1 for p in providers if p["in_rotation"])
    running = bool(getattr(app, "running", False))
    ok = running and in_rotation > 0
    return ok, {
        "status": "ready" if ok else "not ready",
        "bot_running": running,
        "providers_in_rotation": in_rotation,
        "providers_total": len(providers),
    }


# --- Prometheus text format -------------------------------------------------------------


def _esc(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


class _Metrics:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self._declared: set[str] = set()

    def add(self, name: str, kind: str, help_: str, value, labels: dict[str, str] | None = None) -> None:
        if value is None:
            return
        if name not in self._declared:
            self.lines += [f"# HELP {name} {help_}", f"# TYPE {name} {kind}"]
            self._declared.add(name)
        label_s = ""
        if labels:
            label_s = "{" + ",".join(f'{k}="{_esc(str(v))}"' for k, v in labels.items()) + "}"
        if isinstance(value, bool):
            value = int(value)
        self.lines.append(f"{name}{label_s} {value}")

    def render(self) -> str:
        return "\n".join(self.lines) + "\n"


def render_metrics(app) -> str:
    store = app.bot_data["store"]
    stats = store.stats
    provider = app.bot_data["provider"]
    access = app.bot_data["access"]
    m = _Metrics()

    m.add("mbot_build_info", "gauge", "Bot version.", 1, {"version": __version__})
    m.add(
        "mbot_up", "gauge", "1 if the Telegram application is running.", bool(getattr(app, "running", False))
    )
    m.add(
        "mbot_uptime_seconds",
        "gauge",
        "Seconds since this process started.",
        round(time.time() - stats.started_at),
    )
    counters = [
        ("updates", "Telegram updates received."),
        ("searches", "Searches performed."),
        ("empty_searches", "Searches with no results."),
        ("link_lookups", "Titles opened."),
        ("provider_errors", "Searches or lookups that failed at the provider."),
        ("denied", "Updates rejected by access control."),
        ("errors", "Unhandled exceptions."),
    ]
    for field_name, help_ in counters:
        m.add(
            f"mbot_{field_name}_total", "counter", help_ + " Lifetime, persisted.", getattr(stats, field_name)
        )
    m.add("mbot_users_seen", "gauge", "Distinct users who used the bot.", len(stats.users))
    m.add("mbot_allowed_users", "gauge", "Users allowed via /allow.", len(access.store.allowed))
    m.add("mbot_blocked_users", "gauge", "Users blocked via /deny.", len(access.store.blocked))
    m.add("mbot_cache_entries", "gauge", "Cached provider responses.", provider.cache_size())

    for p in provider_snapshot(provider):
        lbl = {"provider": p["name"]}
        m.add(
            "mbot_provider_in_rotation",
            "gauge",
            "1 unless the provider's circuit breaker is open.",
            p["in_rotation"],
            lbl,
        )
        for outcome in ("ok", "failed"):
            m.add(
                "mbot_provider_requests_total",
                "counter",
                "HTTP calls to the provider (after retries).",
                p[f"requests_{outcome}"],
                {**lbl, "outcome": outcome},
            )
        if p["last_latency_ms"] is not None:
            m.add(
                "mbot_provider_last_latency_seconds",
                "gauge",
                "Latency of the last successful call.",
                round(p["last_latency_ms"] / 1000, 4),
                lbl,
            )
        m.add(
            "mbot_provider_skipped_total",
            "counter",
            "Calls skipped because the breaker was open.",
            p["breaker_skipped"],
            lbl,
        )
        m.add(
            "mbot_provider_consecutive_failures",
            "gauge",
            "Current failure streak.",
            p["consecutive_failures"],
            lbl,
        )
    return m.render()


# --- HTTP server ------------------------------------------------------------------------


class MonitorServer:
    def __init__(self, app, host: str, port: int, metrics_token: str | None = None) -> None:
        self.app = app
        self.host = host
        self.port = port
        self.metrics_token = metrics_token
        self._runner: web.AppRunner | None = None

    def make_web_app(self) -> web.Application:
        web_app = web.Application()
        web_app.router.add_get("/healthz", self.healthz)
        web_app.router.add_get("/readyz", self.readyz)
        web_app.router.add_get("/metrics", self.metrics)
        return web_app

    async def healthz(self, request: web.Request) -> web.Response:
        stats = self.app.bot_data["store"].stats
        return web.json_response(
            {"status": "ok", "version": __version__, "uptime_seconds": round(time.time() - stats.started_at)}
        )

    async def readyz(self, request: web.Request) -> web.Response:
        ok, body = readiness(self.app)
        return web.json_response(body, status=200 if ok else 503)

    async def metrics(self, request: web.Request) -> web.Response:
        if self.metrics_token:
            auth = request.headers.get("Authorization", "")
            given = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
            if not hmac.compare_digest(given.encode(), self.metrics_token.encode()):
                return web.Response(status=401, text="unauthorized\n")
        return web.Response(
            text=render_metrics(self.app),
            content_type="text/plain",
            charset="utf-8",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    async def start(self) -> None:
        self._runner = web.AppRunner(self.make_web_app(), access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, self.host, self.port).start()
        log.info("Monitoring on http://%s:%d (/healthz, /readyz, /metrics)", self.host, self.port)

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
