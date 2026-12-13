from __future__ import annotations

import html
from dataclasses import dataclass, field

from telegram import CallbackQuery, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from config import Settings
from models import SearchResult
from providers import BaseProvider
from stats import Stats

SESSION_KEY = "search"


@dataclass
class SearchSession:
    """Per-user state for the most recent search."""

    sid: int
    query: str
    results: list[SearchResult]
    page: int = 0
    links_title: str | None = field(default=None)


def get_provider(context: ContextTypes.DEFAULT_TYPE) -> BaseProvider:
    return context.application.bot_data["provider"]


def get_stats(context: ContextTypes.DEFAULT_TYPE) -> Stats:
    return context.application.bot_data["stats"]


def get_settings(context: ContextTypes.DEFAULT_TYPE) -> Settings:
    return context.application.bot_data["settings"]


def results_text(session: SearchSession, pages: int) -> str:
    q = html.escape(session.query)
    count = len(session.results)
    suffix = f" — page {session.page + 1}/{pages}" if pages > 1 else ""
    return f"🔎 <b>{count}</b> result{'s' if count != 1 else ''} for “{q}”{suffix}\nSelect a title:"


async def safe_edit(query: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    """Edit a message, ignoring Telegram's 'message is not modified' error."""
    try:
        await query.edit_message_text(
            text, reply_markup=markup, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )
    except BadRequest as exc:
        if "not modified" not in str(exc).lower():
            raise
