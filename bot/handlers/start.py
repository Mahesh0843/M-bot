from aiogram import Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from bot.storage.db import Database
from bot.ui.keyboards import RegionCB, regions_kb

router = Router(name="start")

HELP = (
    "🎬 <b>Movie Search Bot</b>\n\n"
    "Send me any movie or series name and I'll show details, the trailer, "
    "and <b>where you can watch it legally</b> in your country, including "
    "services that offer 4K.\n\n"
    "<b>Commands</b>\n"
    "/trending: what's hot this week\n"
    "/upcoming: upcoming movies in your region\n"
    "/lang te|hi|ta|ml|kn|en: popular movies by language\n"
    "/watchlist: your saved titles\n"
    "/region: change your country (now: {region})\n\n"
    "Tip: type <code>@{bot} title</code> in any chat to share a movie."
)


@router.message(CommandStart())
@router.message(Command("help"))
async def cmd_start(message: Message, user_settings: dict) -> None:
    me = await message.bot.me()
    await message.answer(HELP.format(region=user_settings["region"], bot=me.username))


@router.message(Command("region"))
async def cmd_region(message: Message, command: CommandObject, db: Database, user_settings: dict) -> None:
    code = (command.args or "").strip().upper()
    if len(code) == 2 and code.isalpha():
        await db.set_region(message.from_user.id, code)
        await message.answer(f"✅ Region set to <b>{code}</b>.")
        return
    await message.answer(
        f"Your region is <b>{user_settings['region']}</b>. Pick one below, "
        "or send <code>/region XX</code> with any 2-letter country code.",
        reply_markup=regions_kb(),
    )


@router.callback_query(RegionCB.filter())
async def cb_region(call: CallbackQuery, callback_data: RegionCB, db: Database) -> None:
    await db.set_region(call.from_user.id, callback_data.code)
    await call.message.edit_text(f"✅ Region set to <b>{callback_data.code}</b>.")
    await call.answer()
