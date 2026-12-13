"""Inline keyboard builders. Callback data formats (all well under 64 bytes):

  p:<sid>:<page>   show results page
  m:<sid>:<index>  open a title's links
  b:<sid>          back from links to the results page
  noop             inert button (page indicator)

<sid> identifies the search a message belongs to, so buttons on an older
results message can't open titles from a newer search.
"""
from __future__ import annotations

import math

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from models import Link, SearchResult

MAX_BUTTON_TEXT = 60
NOOP = "noop"


def _label(text: str) -> str:
    return text if len(text) <= MAX_BUTTON_TEXT else text[: MAX_BUTTON_TEXT - 1] + "…"


def page_count(total: int, per_page: int) -> int:
    return max(1, math.ceil(total / per_page))


def clamp_page(page: int, total: int, per_page: int) -> int:
    return min(max(page, 0), page_count(total, per_page) - 1)


def results_keyboard(
    results: list[SearchResult], sid: int, page: int, per_page: int
) -> InlineKeyboardMarkup:
    page = clamp_page(page, len(results), per_page)
    start = page * per_page
    rows = [
        [InlineKeyboardButton(_label(r.title), callback_data=f"m:{sid}:{start + i}")]
        for i, r in enumerate(results[start : start + per_page])
    ]
    pages = page_count(len(results), per_page)
    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"p:{sid}:{page - 1}"))
        nav.append(InlineKeyboardButton(f"{page + 1}/{pages}", callback_data=NOOP))
        if page < pages - 1:
            nav.append(InlineKeyboardButton("Next ▶", callback_data=f"p:{sid}:{page + 1}"))
        rows.append(nav)
    return InlineKeyboardMarkup(rows)


def links_keyboard(links: list[Link], sid: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(_label(link.quality), url=link.url)] for link in links]
    rows.append([InlineKeyboardButton("⬅ Back to results", callback_data=f"b:{sid}")])
    return InlineKeyboardMarkup(rows)


def back_keyboard(sid: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("⬅ Back to results", callback_data=f"b:{sid}")]])
