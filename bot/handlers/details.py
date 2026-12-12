from aiogram import Router
from aiogram.types import CallbackQuery, Message

from bot.services.tmdb import TMDBClient, TMDBError, poster_url
from bot.services.watch import build_watch_options
from bot.storage.db import Database
from bot.ui import formatters
from bot.ui.keyboards import TitleCB, results_kb, title_kb, watch_kb

router = Router(name="details")


async def _in_watchlist(db: Database, user_id: int, mt: str, tmdb_id: int) -> bool:
    return any(w["tmdb_id"] == tmdb_id and w["media_type"] == mt for w in await db.watchlist_list(user_id))


async def send_title_card(message: Message, user_id: int, mt: str, tmdb_id: int,
                          tmdb: TMDBClient, db: Database, lang: str) -> None:
    title = await tmdb.details(mt, tmdb_id, lang=lang)
    trailer = await tmdb.trailer_url(mt, tmdb_id)
    kb = title_kb(mt, tmdb_id, trailer, await _in_watchlist(db, user_id, mt, tmdb_id))
    caption = formatters.title_card(title)
    poster = poster_url(title.poster_path)
    if poster:
        await message.answer_photo(poster, caption=caption, reply_markup=kb)
    else:
        await message.answer(caption, reply_markup=kb)


@router.callback_query(TitleCB.filter())
async def on_title_action(call: CallbackQuery, callback_data: TitleCB, tmdb: TMDBClient,
                          db: Database, user_settings: dict) -> None:
    mt, tmdb_id, uid = callback_data.mt, callback_data.id, call.from_user.id
    try:
        match callback_data.action:
            case "open":
                await call.answer()
                await send_title_card(call.message, uid, mt, tmdb_id, tmdb, db, user_settings["lang"])

            case "watch":
                await call.answer()
                title = await tmdb.details(mt, tmdb_id, lang=user_settings["lang"])
                options = build_watch_options(await tmdb.watch_providers(mt, tmdb_id), user_settings["region"])
                await call.message.answer(
                    formatters.watch_options(title.title, options),
                    reply_markup=watch_kb(options.link),
                    disable_web_page_preview=True,
                )

            case "add" | "rm":
                if callback_data.action == "add":
                    title = await tmdb.details(mt, tmdb_id, lang=user_settings["lang"])
                    await db.watchlist_add(uid, tmdb_id, mt, title.title)
                    await call.answer("Added to watchlist ✅")
                else:
                    await db.watchlist_remove(uid, tmdb_id, mt)
                    await call.answer("Removed from watchlist")
                trailer = await tmdb.trailer_url(mt, tmdb_id)
                await call.message.edit_reply_markup(
                    reply_markup=title_kb(mt, tmdb_id, trailer, callback_data.action == "add")
                )

            case "similar":
                await call.answer()
                items = await tmdb.similar(mt, tmdb_id)
                if not items:
                    await call.message.answer("No recommendations for this title yet.")
                else:
                    await call.message.answer("🎯 You might also like:", reply_markup=results_kb(items))
    except TMDBError:
        await call.answer("⚠️ Could not reach the movie database, try again.", show_alert=True)
