from aiogram import Router
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.storage.db import Database
from bot.ui.keyboards import TitleCB

router = Router(name="watchlist")


@router.message(Command("watchlist"))
async def cmd_watchlist(message: Message, db: Database) -> None:
    items = await db.watchlist_list(message.from_user.id)
    if not items:
        await message.answer("Your watchlist is empty. Open any title and tap ➕ Watchlist.")
        return
    kb = InlineKeyboardBuilder()
    for w in items[:50]:
        icon = "🎬" if w["media_type"] == "movie" else "📺"
        kb.row(InlineKeyboardButton(
            text=f"{icon} {w['title']}",
            callback_data=TitleCB(action="open", mt=w["media_type"], id=w["tmdb_id"]).pack(),
        ))
    await message.answer(f"📌 <b>Your watchlist</b> ({len(items)})", reply_markup=kb.as_markup())
