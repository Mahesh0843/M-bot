from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot.services.tmdb import TMDBClient, TMDBError
from bot.ui.keyboards import PageCB, results_kb

router = Router(name="search")


async def _render(tmdb: TMDBClient, query: str, page: int, lang: str):
    items, total = await tmdb.search(query, page=page, lang=lang)
    if not items:
        return f"😕 Nothing found for “{query}”. Check the spelling or try the original title.", None
    text = f"🔎 Results for “{query}” (page {page}/{total}):"
    return text, results_kb(items, page, total)


@router.message(F.text & ~F.text.startswith("/"))
async def on_text(message: Message, state: FSMContext, tmdb: TMDBClient, user_settings: dict) -> None:
    query = message.text.strip()[:100]
    await state.update_data(query=query)
    try:
        text, kb = await _render(tmdb, query, 1, user_settings["lang"])
    except TMDBError:
        await message.answer("⚠️ The movie database is not responding. Please try again shortly.")
        return
    await message.answer(text, reply_markup=kb, parse_mode=None)


@router.callback_query(PageCB.filter())
async def on_page(call: CallbackQuery, callback_data: PageCB, state: FSMContext,
                  tmdb: TMDBClient, user_settings: dict) -> None:
    query = (await state.get_data()).get("query")
    if not query:
        await call.answer("Search expired, send the title again.", show_alert=True)
        return
    try:
        text, kb = await _render(tmdb, query, callback_data.page, user_settings["lang"])
    except TMDBError:
        await call.answer("Service unavailable, try again.", show_alert=True)
        return
    await call.message.edit_text(text, reply_markup=kb, parse_mode=None)
    await call.answer()
