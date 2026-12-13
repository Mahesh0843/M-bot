"""Entry point: python bot.py"""

from __future__ import annotations

import logging

from telegram import BotCommand, Update
from telegram.ext import Application, ContextTypes

import handlers
from config import ConfigError, Settings
from providers import get_provider

log = logging.getLogger("bot")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text("Something went wrong. Please try again.")
        except Exception:  # noqa: BLE001 - never let the error handler raise
            pass


async def post_init(app: Application) -> None:
    await app.bot.set_my_commands(
        [BotCommand("start", "Start the bot"), BotCommand("help", "How to use the bot")]
    )


async def post_shutdown(app: Application) -> None:
    await app.bot_data["provider"].close()


def build_app(settings: Settings) -> Application:
    app = (
        Application.builder()
        .token(settings.bot_token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    app.bot_data["settings"] = settings
    app.bot_data["provider"] = get_provider(settings)
    handlers.register(app)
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
    if settings.webhook_url:
        log.info("Starting webhook on port %d at %s", settings.port, settings.webhook_path)
        app.run_webhook(
            listen="0.0.0.0",
            port=settings.port,
            url_path=settings.webhook_path.lstrip("/"),
            webhook_url=f"{settings.webhook_url}{settings.webhook_path}",
            secret_token=settings.webhook_secret,
            allowed_updates=Update.ALL_TYPES,
        )
    else:
        log.info("Starting long polling")
        app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
