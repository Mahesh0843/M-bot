from __future__ import annotations

import html
import logging

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from handlers.common import (
    SESSION_KEY,
    SearchSession,
    get_provider,
    get_settings,
    get_stats,
    results_text,
    safe_edit,
)
from keyboards import back_keyboard, clamp_page, links_keyboard, page_count, results_keyboard
from providers import ProviderError

log = logging.getLogger(__name__)

EXPIRED_TEXT = "This search has expired. Send the title again to search."
CALLBACK_PATTERN = r"^(p|m|b):\d+(:\d+)?$"


def _session_for(context: ContextTypes.DEFAULT_TYPE, sid: int) -> SearchSession | None:
    session = context.user_data.get(SESSION_KEY)
    if not isinstance(session, SearchSession) or session.sid != sid:
        return None
    if session.is_expired(get_settings(context).session_ttl):
        context.user_data.pop(SESSION_KEY, None)
        return None
    return session


async def on_noop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.callback_query.answer()


async def on_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    action, sid_s, *rest = query.data.split(":")
    session = _session_for(context, int(sid_s))
    if session is None:
        await query.answer(EXPIRED_TEXT, show_alert=True)
        return

    per_page = get_settings(context).results_per_page

    if action in ("p", "b"):
        if action == "p":
            session.page = clamp_page(int(rest[0]), len(session.results), per_page)
        await query.answer()
        await safe_edit(
            query,
            results_text(session, page_count(len(session.results), per_page)),
            results_keyboard(session.results, session.sid, session.page, per_page),
        )
        return

    # action == "m": open a title
    index = int(rest[0])
    if not 0 <= index < len(session.results):
        await query.answer(EXPIRED_TEXT, show_alert=True)
        return
    item = session.results[index]
    await query.answer()
    await query.message.chat.send_action(ChatAction.TYPING)

    title = html.escape(item.title)
    stats = get_stats(context)
    stats.link_lookups += 1
    try:
        links = await get_provider(context).get_links(item.id)
    except ProviderError as exc:
        stats.provider_errors += 1
        log.warning("get_links failed for %r: %s", item.id, exc)
        await safe_edit(
            query,
            f"🎬 <b>{title}</b>\n\n⚠️ Couldn't fetch options. Please try again later.",
            back_keyboard(session.sid),
        )
        return

    if not links:
        await safe_edit(
            query, f"🎬 <b>{title}</b>\n\nNo options available for this title.", back_keyboard(session.sid)
        )
        return

    await safe_edit(query, f"🎬 <b>{title}</b>\n\nChoose an option:", links_keyboard(links, session.sid))
