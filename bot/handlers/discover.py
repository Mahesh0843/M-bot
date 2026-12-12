from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from bot.services.tmdb import TMDBClient, TMDBError
from bot.ui.keyboards import results_kb

router = Router(name="discover")

LANGUAGES = {
    "te": "Telugu", "hi": "Hindi", "ta": "Tamil", "ml": "Malayalam",
    "kn": "Kannada", "en": "English", "ko": "Korean", "ja": "Japanese",
}


@router.message(Command("trending"))
async def cmd_trending(message: Message, tmdb: TMDBClient) -> None:
    try:
        items = await tmdb.trending()
    except TMDBError:
        await message.answer("⚠️ Couldn't load trending titles right now.")
        return
    await message.answer("🔥 <b>Trending this week</b>", reply_markup=results_kb(items))


@router.message(Command("upcoming"))
async def cmd_upcoming(message: Message, tmdb: TMDBClient, user_settings: dict) -> None:
    try:
        items = await tmdb.upcoming(user_settings["region"])
    except TMDBError:
        await message.answer("⚠️ Couldn't load upcoming movies right now.")
        return
    await message.answer(
        f"🗓 <b>Upcoming in {user_settings['region']}</b>", reply_markup=results_kb(items)
    )


@router.message(Command("lang"))
async def cmd_lang(message: Message, command: CommandObject, tmdb: TMDBClient, user_settings: dict) -> None:
    code = (command.args or "").strip().lower()
    if code not in LANGUAGES:
        opts = ", ".join(f"<code>{k}</code> {v}" for k, v in LANGUAGES.items())
        await message.answer(f"Usage: <code>/lang te</code>\nAvailable: {opts}")
        return
    try:
        items = await tmdb.discover_by_language(code, user_settings["region"])
    except TMDBError:
        await message.answer("⚠️ Couldn't load movies right now.")
        return
    await message.answer(f"🍿 <b>Popular {LANGUAGES[code]} movies</b>", reply_markup=results_kb(items))
