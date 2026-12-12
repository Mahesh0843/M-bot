from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.models import TitleSummary
from bot.ui.formatters import summary_label


class TitleCB(CallbackData, prefix="t"):
    action: str  # open | watch | add | rm | similar
    mt: str
    id: int


class PageCB(CallbackData, prefix="p"):
    page: int


class RegionCB(CallbackData, prefix="r"):
    code: str


POPULAR_REGIONS = ["IN", "US", "GB", "CA", "AU", "AE", "SG", "DE"]


def results_kb(items: list[TitleSummary], page: int = 1, total_pages: int = 1) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for t in items[:10]:
        kb.row(InlineKeyboardButton(
            text=summary_label(t),
            callback_data=TitleCB(action="open", mt=t.media_type, id=t.id).pack(),
        ))
    nav = []
    if page > 1:
        nav.append(InlineKeyboardButton(text="« Prev", callback_data=PageCB(page=page - 1).pack()))
    if page < total_pages:
        nav.append(InlineKeyboardButton(text="Next »", callback_data=PageCB(page=page + 1).pack()))
    if nav:
        kb.row(*nav)
    return kb.as_markup()


def title_kb(mt: str, tmdb_id: int, trailer: str | None, in_watchlist: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    row = [InlineKeyboardButton(
        text="📺 Where to watch",
        callback_data=TitleCB(action="watch", mt=mt, id=tmdb_id).pack(),
    )]
    if trailer:
        row.insert(0, InlineKeyboardButton(text="▶️ Trailer", url=trailer))
    kb.row(*row)
    kb.row(
        InlineKeyboardButton(
            text="✅ In watchlist (remove)" if in_watchlist else "➕ Watchlist",
            callback_data=TitleCB(action="rm" if in_watchlist else "add", mt=mt, id=tmdb_id).pack(),
        ),
        InlineKeyboardButton(
            text="🎯 Similar",
            callback_data=TitleCB(action="similar", mt=mt, id=tmdb_id).pack(),
        ),
    )
    return kb.as_markup()


def watch_kb(link: str | None) -> InlineKeyboardMarkup | None:
    if not link:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔗 Open on JustWatch", url=link)]])


def regions_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for code in POPULAR_REGIONS:
        kb.button(text=code, callback_data=RegionCB(code=code).pack())
    kb.adjust(4)
    return kb.as_markup()
