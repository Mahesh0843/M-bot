"""Pre-launch checks: python bot.py --check [--query TEXT] [--skip-telegram]

Verifies configuration, the data directory, every provider (health, search,
links, response shape) and, unless skipped, the Telegram bot token.
Exit code 0 = ready to go live, 1 = something must be fixed.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from config import ConfigError, Settings
from providers import get_provider
from providers.base import BaseProvider, ProviderError

PASS, WARN, FAIL = "PASS", "WARN", "FAIL"
_ICON = {PASS: "✅", WARN: "⚠️ ", FAIL: "❌"}


@dataclass
class Check:
    status: str
    name: str
    detail: str


def _timed(started: float) -> str:
    return f"{(time.perf_counter() - started) * 1000:.0f} ms"


def check_settings(settings: Settings) -> list[Check]:
    out = [Check(PASS, "config", "settings loaded")]
    if not settings.admin_ids:
        out.append(Check(WARN, "admins", "ADMIN_IDS is empty: no /stats, /health, /allow or error alerts"))
    else:
        out.append(Check(PASS, "admins", f"{len(settings.admin_ids)} admin(s)"))
    out.append(Check(PASS, "access", f"ACCESS_MODE={settings.access_mode}"))
    if settings.webhook_url:
        detail = f"webhook {settings.webhook_url}{settings.webhook_path} on port {settings.port}"
        out.append(
            Check(
                PASS if settings.webhook_secret else WARN,
                "mode",
                detail + ("" if settings.webhook_secret else " (set WEBHOOK_SECRET)"),
            )
        )
    else:
        out.append(Check(PASS, "mode", "long polling"))
    if (
        settings.monitor_port
        and settings.monitor_host not in ("127.0.0.1", "localhost")
        and not settings.metrics_token
    ):
        out.append(
            Check(WARN, "monitoring", f"/metrics exposed on {settings.monitor_host} without METRICS_TOKEN")
        )
    elif settings.monitor_port:
        out.append(Check(PASS, "monitoring", f"http://{settings.monitor_host}:{settings.monitor_port}"))
    else:
        out.append(Check(WARN, "monitoring", "MONITOR_PORT=0: no /healthz for your platform's health checks"))
    for cfg in settings.provider_configs():
        if cfg.base_url.startswith("http://") and not cfg.base_url.startswith(
            ("http://127.", "http://localhost")
        ):
            out.append(Check(WARN, f"provider {cfg.name}", f"{cfg.base_url} is not HTTPS"))
    return out


def check_data_dir(settings: Settings) -> Check:
    if not settings.persistence:
        return Check(WARN, "persistence", "PERSISTENCE=false: access changes and stats are lost on restart")
    path = Path(settings.data_dir)
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path, prefix=".preflight-"):
            pass
    except OSError as exc:
        return Check(FAIL, "persistence", f"DATA_DIR {path} is not writable: {exc}")
    return Check(PASS, "persistence", f"DATA_DIR {path.resolve()} is writable")


async def check_member(provider: BaseProvider, query: str) -> list[Check]:
    name = f"provider {provider.name}"
    out = []
    report = await provider.health()
    if report.ok is False:
        out.append(Check(WARN, name, f"health check failed: {report.detail}"))
    elif report.ok:
        out.append(Check(PASS, name, f"health: {report.detail}"))

    started = time.perf_counter()
    try:
        results = await provider.search(query)
    except ProviderError as exc:
        return out + [Check(FAIL, name, f"search {query!r} failed: {exc}")]
    if not results:
        return out + [
            Check(
                WARN,
                name,
                f"search {query!r} returned no results ({_timed(started)}); "
                "try --query with a title your API has",
            )
        ]
    titles = ", ".join(r.title for r in results[:3])
    out.append(
        Check(PASS, name, f"search {query!r}: {len(results)} result(s) in {_timed(started)} — {titles}")
    )

    started = time.perf_counter()
    try:
        links = await provider.get_links(results[0].id)
    except ProviderError as exc:
        return out + [Check(FAIL, name, f"links for {results[0].title!r} failed: {exc}")]
    if not links:
        return out + [
            Check(WARN, name, f"no links for {results[0].title!r} (API returned none, or none were http(s))")
        ]
    qualities = ", ".join(link.quality for link in links[:5])
    out.append(
        Check(PASS, name, f"links for {results[0].title!r}: {len(links)} in {_timed(started)} — {qualities}")
    )
    insecure = [link.url for link in links if link.url.startswith("http://")]
    if insecure:
        out.append(Check(WARN, name, f"{len(insecure)} link(s) use plain http://"))
    return out


async def check_providers(settings: Settings, query: str) -> list[Check]:
    try:
        provider = get_provider(settings)
    except ConfigError as exc:
        return [Check(FAIL, "providers", str(exc))]
    try:
        out = []
        for member in provider.members():
            out += await check_member(member, query)
        return out
    finally:
        await provider.close()


async def check_telegram(settings: Settings) -> list[Check]:
    from telegram import Bot
    from telegram.error import InvalidToken, NetworkError, TelegramError

    try:
        async with Bot(settings.bot_token) as tg:
            me = await tg.get_me()
            info = await tg.get_webhook_info()
    except InvalidToken:
        return [Check(FAIL, "telegram", "BOT_TOKEN was rejected by Telegram (revoked or mistyped)")]
    except NetworkError as exc:
        return [Check(FAIL, "telegram", f"cannot reach api.telegram.org: {exc}")]
    except TelegramError as exc:
        return [Check(FAIL, "telegram", f"Telegram error: {exc}")]
    out = [Check(PASS, "telegram", f"token OK: @{me.username} (id {me.id})")]
    if info.url and not settings.webhook_url:
        out.append(
            Check(WARN, "telegram", "a webhook is set but WEBHOOK_URL is empty; polling will remove it")
        )
    if info.last_error_message:
        out.append(Check(WARN, "telegram", f"last webhook error: {info.last_error_message}"))
    if info.pending_update_count:
        out.append(Check(PASS, "telegram", f"{info.pending_update_count} pending update(s) waiting"))
    return out


async def run_checks(settings: Settings, query: str, telegram: bool) -> list[Check]:
    checks = check_settings(settings)
    checks.append(check_data_dir(settings))
    checks += await check_providers(settings, query)
    if telegram:
        checks += await check_telegram(settings)
    else:
        checks.append(Check(WARN, "telegram", "skipped (--skip-telegram)"))
    return checks


def print_report(checks: list[Check]) -> int:
    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"{_ICON[c.status]} {c.status}  {c.name.ljust(width)}  {c.detail}")
    fails = sum(c.status == FAIL for c in checks)
    warns = sum(c.status == WARN for c in checks)
    print()
    print(f"{'NOT READY' if fails else 'READY'}: {fails} failure(s), {warns} warning(s)")
    return 1 if fails else 0


def main(query: str, telegram: bool) -> int:
    try:
        settings = Settings.from_env(require_token=telegram)
    except ConfigError as exc:
        print(f"❌ FAIL  config  {exc}")
        return 1
    if not telegram and not os.getenv("BOT_TOKEN"):
        settings = Settings(**{**settings.__dict__, "bot_token": "unused"})
    return print_report(asyncio.run(run_checks(settings, query, telegram)))
