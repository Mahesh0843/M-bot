"""Admin commands: /stats, /health. Plus /whoami for everyone."""

from __future__ import annotations

import html
import time
from urllib.parse import urlsplit

from telegram import Update
from telegram.ext import ContextTypes

from handlers.access import admin_only
from handlers.common import get_provider, get_settings, get_stats


def _fmt_time(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "never"


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    settings = get_settings(context)
    role = (
        "admin" if settings.is_admin(user.id) else ("user" if settings.is_allowed(user.id) else "no access")
    )
    await update.effective_message.reply_html(f"Your Telegram ID: <code>{user.id}</code>\nRole: {role}")


@admin_only
async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = get_stats(context)
    settings = get_settings(context)
    provider = get_provider(context)
    lines = [
        "<b>📊 Bot stats</b> (since last restart)",
        f"Uptime: {s.uptime()}",
        f"Access mode: {settings.access_mode}",
        f"Users seen: {len(s.users)}",
        f"Searches: {s.searches} ({s.empty_searches} with no results)",
        f"Link lookups: {s.link_lookups}",
        f"Provider errors: {s.provider_errors}",
        f"Unhandled errors: {s.errors}",
        f"Denied updates: {s.denied} from {len(s.denied_users)} user(s)",
        f"Cached API entries: {provider.cache_size()}",
    ]
    if s.denied_users:
        recent = ", ".join(f"<code>{uid}</code>" for uid in sorted(s.denied_users)[:10])
        lines.append(f"Denied IDs: {recent}")
    await update.effective_message.reply_html("\n".join(lines))


@admin_only
async def health_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings = get_settings(context)
    provider = get_provider(context)
    report = await provider.health()
    icon = {True: "✅", False: "❌", None: "➖"}[report.ok]
    latency = f" ({report.latency_ms:.0f} ms)" if report.latency_ms is not None else ""
    host = urlsplit(settings.api_base_url).netloc
    lines = [
        "<b>🩺 Health</b>",
        f"Bot: ✅ running, uptime {get_stats(context).uptime()}",
        f"Provider: <code>{html.escape(settings.provider)}</code> → {html.escape(host)}",
        f"API check: {icon} {html.escape(report.detail)}{latency}",
    ]
    last_ok = getattr(provider, "last_ok_at", None)
    last_err = getattr(provider, "last_error", None)
    if hasattr(provider, "last_ok_at"):
        lines.append(f"Last API success: {_fmt_time(last_ok)}")
        lines.append(f"Last API error: {html.escape(last_err) if last_err else 'none'}")
    await update.effective_message.reply_html("\n".join(lines))
