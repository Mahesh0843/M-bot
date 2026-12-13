from __future__ import annotations

import logging
import os

from dotenv import load_dotenv
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from providers import ApiProvider, BaseProvider
from providers.api_provider import ProviderError

load_dotenv()
logging.basicConfig(
    format="%(asctime)s %(name)s %(levelname)s: %(message)s", level=logging.INFO
)
log = logging.getLogger("bot")

MAX_RESULTS = 10
CALLBACK_PREFIX = "movie:"  # callback_data is limited to 64 bytes


def provider(context: ContextTypes.DEFAULT_TYPE) -> BaseProvider:
    return context.application.bot_data["provider"]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Hi! Send me a movie name and I'll search for it."
    )


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.message.text.strip()
    try:
        results = await provider(context).search(query)
    except ProviderError:
        await update.message.reply_text("The search service is unavailable. Try again later.")
        return

    if not results:
        await update.message.reply_text(f"No results for “{query}”.")
        return

    keyboard = [
        [InlineKeyboardButton(str(r["title"])[:60], callback_data=f"{CALLBACK_PREFIX}{r['id']}"[:64])]
        for r in results[:MAX_RESULTS]
    ]
    await update.message.reply_text(
        "Select a title:", reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def on_select(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    await q.answer()
    movie_id = q.data.removeprefix(CALLBACK_PREFIX)

    try:
        links = await provider(context).get_links(movie_id)
    except ProviderError:
        await q.edit_message_text("Couldn't fetch links. Try again later.")
        return

    if not links:
        await q.edit_message_text("No links available for this title.")
        return

    buttons = [
        [InlineKeyboardButton(str(l.get("quality", "Link")), url=l["url"])]
        for l in links
    ]
    await q.edit_message_text(
        "Available options:", reply_markup=InlineKeyboardMarkup(buttons)
    )


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception", exc_info=context.error)


async def post_shutdown(app: Application) -> None:
    await app.bot_data["provider"].close()


def main() -> None:
    token = os.getenv("BOT_TOKEN")
    if not token:
        raise SystemExit("BOT_TOKEN is not set (see .env.example)")

    app = Application.builder().token(token).post_shutdown(post_shutdown).build()
    app.bot_data["provider"] = ApiProvider()  # swap for another BaseProvider here

    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_select, pattern=f"^{CALLBACK_PREFIX}"))
    app.add_error_handler(on_error)

    app.run_polling()


if __name__ == "__main__":
    main()
