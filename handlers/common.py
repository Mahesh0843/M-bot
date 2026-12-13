from __future__ import annotations

import html
import time
from dataclasses import dataclass, field

from telegram import CallbackQuery, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from access_policy import AccessPolicy
from config import Settings
from models import SearchResult
from providers import BaseProvider
from stats import Stats
from storage import StateStore

SESSION_KEY = "search"
MAX_STORED_RESULTS = 50  # keeps persisted sessions small


@dataclass
class SearchSession:
    """Per-user state for the most recent search."""

    sid: int
    query: str
    results: list[SearchResult]
    page: int = 0
    created_at: float = field(default_factory=time.time)

    def is_expired(self, ttl: int) -> bool:
        age = time.time() - getattr(self, "created_at", 0.0)
        return age > ttl or age < 0


def get_provider(context: ContextTypes.DEFAULT_TYPE) -> BaseProvider:
    return context.application.bot_data["provider"]


def get_store(context: ContextTypes.DEFAULT_TYPE) -> StateStore:
    return context.application.bot_data["store"]


def get_stats(context: ContextTypes.DEFAULT_TYPE) -> Stats:
    return get_store(context).stats


def get_access(context: ContextTypes.DEFAULT_TYPE) -> AccessPolicy:
    return context.application.bot_data["access"]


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
