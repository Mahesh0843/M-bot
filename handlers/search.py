from __future__ import annotations

import html
import logging
import time

from telegram import Update
from telegram.constants import ChatAction, ParseMode
from telegram.ext import ContextTypes

from handlers.common import (
    MAX_STORED_RESULTS,
    SESSION_KEY,
    SearchSession,
    get_provider,
    get_settings,
    get_stats,
    results_text,
)
from keyboards import page_count, results_keyboard
from providers import ProviderError

log = logging.getLogger(__name__)

COOLDOWN_SECONDS = 1.0
MAX_QUERY_LENGTH = 100


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.message
    query = " ".join((message.text or "").split())
    if not query:
        return
    if len(query) > MAX_QUERY_LENGTH:
        await message.reply_text(f"Please keep searches under {MAX_QUERY_LENGTH} characters.")
        return

    now = time.time()  # wall clock: user_data is persisted across restarts
    if 0 <= now - context.user_data.get("last_search_at", 0.0) < COOLDOWN_SECONDS:
        await message.reply_text("⏳ Slow down a little, then try again.")
        return
    context.user_data["last_search_at"] = now

    stats = get_stats(context)
    stats.searches += 1
    await message.chat.send_action(ChatAction.TYPING)
    try:
        results = await get_provider(context).search(query)
    except ProviderError as exc:
        stats.provider_errors += 1
        log.warning("Search failed for %r: %s", query, exc)
        await message.reply_text("⚠️ The search service is unavailable. Please try again later.")
        return

    if not results:
        stats.empty_searches += 1
        await message.reply_text(f"No results for “{html.escape(query)}”.", parse_mode=ParseMode.HTML)
        return

    sid = context.user_data.get("next_sid", 1)
    context.user_data["next_sid"] = sid + 1
    session = SearchSession(sid=sid, query=query, results=results[:MAX_STORED_RESULTS])
    context.user_data[SESSION_KEY] = session

    per_page = get_settings(context).results_per_page
    await message.reply_text(
        results_text(session, page_count(len(session.results), per_page)),
        reply_markup=results_keyboard(session.results, sid, 0, per_page),
        parse_mode=ParseMode.HTML,
    )
