from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from config import ConfigError, Settings
from providers import BaseProvider, ProviderError, get_provider

log = logging.getLogger("bot")

MAX_RESULTS = 10
CALLBACK_PREFIX = "movie:"


def provider(context: ContextTypes.DEFAULT_TYPE) -> BaseProvider:
    return context.application.bot_data["provider"]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text("Hi! Send me a movie name and I'll search for it.")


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
        [InlineKeyboardButton(r.title[:60], callback_data=f"{CALLBACK_PREFIX}{r.id}"[:64])]
        for r in results[:MAX_RESULTS]
    ]
    await update.message.reply_text("Select a title:", reply_markup=InlineKeyboardMarkup(keyboard))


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
    buttons = [[InlineKeyboardButton(link.quality, url=link.url)] for link in links]
    await q.edit_message_text("Available options:", reply_markup=InlineKeyboardMarkup(buttons))


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception", exc_info=context.error)


async def post_shutdown(app: Application) -> None:
    await app.bot_data["provider"].close()


def build_app(settings: Settings) -> Application:
    app = Application.builder().token(settings.bot_token).post_shutdown(post_shutdown).build()
    app.bot_data["settings"] = settings
    app.bot_data["provider"] = get_provider(settings)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_select, pattern=f"^{CALLBACK_PREFIX}"))
    app.add_error_handler(on_error)
    return app


def main() -> None:
    try:
        settings = Settings.from_env()
        logging.basicConfig(
            format="%(asctime)s %(name)s %(levelname)s: %(message)s", level=settings.log_level
        )
        logging.getLogger("httpx").setLevel(logging.WARNING)  # PTB logs every poll otherwise
        app = build_app(settings)
    except ConfigError as exc:
        raise SystemExit(f"Configuration error: {exc}") from None
    app.run_polling()


if __name__ == "__main__":
    main()
