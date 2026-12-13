"""Admin commands: /stats, /health, /users, /allow, /deny, /unblock. Plus /whoami for everyone."""

from __future__ import annotations

import asyncio
import html
import logging
import time
from urllib.parse import urlsplit

from telegram import Update
from telegram.ext import ContextTypes

from handlers.access import admin_only
from handlers.common import get_access, get_provider, get_settings, get_stats, get_store
from version import __version__

log = logging.getLogger(__name__)


def _fmt_time(ts: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts)) if ts else "never"


async def whoami(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    role = get_access(context).role(user.id)
    await update.effective_message.reply_html(f"Your Telegram ID: <code>{user.id}</code>\nRole: {role}")


@admin_only
async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    s = get_stats(context)
    settings = get_settings(context)
    provider = get_provider(context)
    lines = [
        f"<b>📊 Bot stats</b> (since {_fmt_time(s.since)})",
        f"Uptime: {s.uptime()}",
        f"Access mode: {settings.access_mode}",
        f"Updates: {s.updates}",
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


_ICON = {True: "✅", False: "❌", None: "➖"}


def _member_lines(provider, state) -> list[str]:
    host = urlsplit(getattr(provider, "base_url", "")).netloc
    head = f"<b>{html.escape(provider.label)}</b> (<code>{html.escape(provider.name)}</code>)"
    if host:
        head += f" → {html.escape(host)}"
    lines = [head]
    if state is not None:
        latency = f", last {state.last_latency_ms:.0f} ms" if state.last_latency_ms is not None else ""
        lines.append(
            f"  Status: {html.escape(state.describe())} — {state.successes} ok, {state.failures} failed, "
            f"{state.skipped} skipped{latency}"
        )
    if hasattr(provider, "last_ok_at"):
        lines.append(f"  Last success: {_fmt_time(provider.last_ok_at)}")
        last_err = provider.last_error
        lines.append(f"  Last error: {html.escape(last_err) if last_err else 'none'}")
    return lines


@admin_only
async def health_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    provider = get_provider(context)
    members = provider.members()
    states = getattr(provider, "state", {})
    reports = await asyncio.gather(*(m.health() for m in members))

    lines = [
        "<b>🩺 Health</b>",
        f"Bot: ✅ running v{__version__}, uptime {get_stats(context).uptime()}",
    ]
    if len(members) > 1:
        overall = await provider.health()
        lines.append(f"Providers: {_ICON[overall.ok]} {html.escape(overall.detail)}")
    for member, report in zip(members, reports, strict=True):
        latency = f" ({report.latency_ms:.0f} ms)" if report.latency_ms is not None else ""
        lines.append("")
        lines.extend(_member_lines(member, states.get(member.name)))
        lines.append(f"  Check: {_ICON[report.ok]} {html.escape(report.detail)}{latency}")
    await update.effective_message.reply_html("\n".join(lines))


# --- user management ----------------------------------------------------------

USAGE = {
    "allow": "/allow <user_id> [more ids…] — give access (also unblocks)",
    "deny": "/deny <user_id> [more ids…] — remove access and block",
    "unblock": "/unblock <user_id> [more ids…] — lift a block",
}


def _parse_ids(args: list[str]) -> tuple[list[int], list[str]]:
    ids, bad = [], []
    for arg in args:
        for part in arg.replace(",", " ").split():
            (ids if part.isdigit() and int(part) > 0 else bad).append(int(part) if part.isdigit() else part)
    return ids, bad


async def _change_access(update: Update, context: ContextTypes.DEFAULT_TYPE, action: str) -> None:
    ids, bad = _parse_ids(context.args or [])
    msg = update.effective_message
    if not ids:
        await msg.reply_text(f"Usage: {USAGE[action]}")
        return
    access = get_access(context)
    lines = []
    for uid in ids:
        if action != "allow" and access.is_admin(uid):
            lines.append(f"⚠️ <code>{uid}</code> is an admin (set in ADMIN_IDS); not changed.")
            continue
        getattr(access, action)(uid)
        lines.append(f"✅ <code>{uid}</code>: {access.role(uid)}")
        log.info("Admin %s ran /%s %s", update.effective_user.id, action, uid)
    if bad:
        lines.append("Ignored (not numeric IDs): " + html.escape(", ".join(map(str, bad))))
    if action == "unblock" and access.settings.access_mode == "private":
        lines.append("ℹ️ Private mode: use /allow to give unblocked users access.")
    try:
        saved = get_store(context).save()
    except OSError as exc:
        log.error("Failed to save state: %s", exc)
        lines.append("❌ Could not save to disk; the change is active until restart.")
    else:
        if get_store(context).path is None:
            lines.append("ℹ️ Persistence is off; this change lasts until restart.")
        elif not saved:
            lines.append("ℹ️ Nothing changed.")
    await msg.reply_html("\n".join(lines))


@admin_only
async def allow_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _change_access(update, context, "allow")


@admin_only
async def deny_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _change_access(update, context, "deny")


@admin_only
async def unblock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await _change_access(update, context, "unblock")


def _id_list(ids) -> str:
    return ", ".join(f"<code>{i}</code>" for i in sorted(ids)) or "—"


@admin_only
async def users_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    access = get_access(context)
    store = get_store(context)
    settings = access.settings
    lines = [
        f"<b>👥 Access</b> — mode: <b>{settings.access_mode}</b>",
        f"Admins (ADMIN_IDS): {_id_list(settings.admin_ids)}",
        f"Allowed (ALLOWED_USER_IDS): {_id_list(settings.allowed_user_ids)}",
        f"Allowed (via /allow): {_id_list(store.allowed)}",
        f"Blocked (via /deny): {_id_list(store.blocked)}",
    ]
    if settings.access_mode == "public":
        lines.append("ℹ️ Public mode: everyone except blocked users can use the bot.")
    await update.effective_message.reply_html("\n".join(lines))
