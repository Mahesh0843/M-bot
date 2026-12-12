from html import escape

from aiogram import Router
from aiogram.types import InlineQuery, InlineQueryResultArticle, InputTextMessageContent

from bot.services.tmdb import TMDBClient, TMDBError, poster_url
from bot.ui.formatters import summary_label

router = Router(name="inline")


@router.inline_query()
async def on_inline(query: InlineQuery, tmdb: TMDBClient, user_settings: dict) -> None:
    text = query.query.strip()
    if len(text) < 2:
        await query.answer([], cache_time=5)
        return
    try:
        items, _ = await tmdb.search(text, lang=user_settings["lang"])
    except TMDBError:
        await query.answer([], cache_time=5)
        return

    me = await query.bot.me()
    results = []
    for t in items[:20]:
        url = f"https://www.themoviedb.org/{t.media_type}/{t.id}"
        body = (
            f"<b>{escape(summary_label(t))}</b>  ⭐ {t.rating}\n\n{escape(t.overview[:500])}\n\n"
            f"<a href=\"{url}\">TMDB</a> · Where to watch: @{me.username}"
        )
        results.append(InlineQueryResultArticle(
            id=f"{t.media_type}-{t.id}",
            title=summary_label(t),
            description=t.overview[:120],
            thumbnail_url=poster_url(t.poster_path),
            input_message_content=InputTextMessageContent(message_text=body, parse_mode="HTML"),
        ))
    await query.answer(results, cache_time=300)
