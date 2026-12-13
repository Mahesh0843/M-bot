"""Entry point: python bot.py"""

from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import time
from pathlib import Path

from telegram import BotCommand, BotCommandScopeChat, Update
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import Application, ContextTypes, PersistenceInput, PicklePersistence

import handlers
from access_policy import AccessPolicy
from config import ConfigError, Settings
from providers import get_provider
from storage import StateStore

log = logging.getLogger("bot")

ALERT_INTERVAL_SECONDS = 60
SAVE_INTERVAL_SECONDS = 60
STATE_FILE = "state.json"
SESSIONS_FILE = "sessions.pickle"
USER_COMMANDS = [
    BotCommand("start", "Start the bot"),
    BotCommand("help", "How to use the bot"),
    BotCommand("whoami", "Show your Telegram ID"),
]
ADMIN_COMMANDS = USER_COMMANDS + [
    BotCommand("stats", "Usage statistics (admin)"),
    BotCommand("health", "API health check (admin)"),
    BotCommand("users", "List allowed and blocked users (admin)"),
    BotCommand("allow", "Give a user access (admin)"),
    BotCommand("deny", "Remove access and block a user (admin)"),
    BotCommand("unblock", "Lift a block (admin)"),
]


async def notify_admins(app: Application, text: str) -> None:
    """Send an HTML message to every admin, at most once per ALERT_INTERVAL_SECONDS."""
    settings: Settings = app.bot_data["settings"]
    if not settings.admin_alerts or not settings.admin_ids:
        return
    now = time.monotonic()
    if now - app.bot_data.get("last_alert_at", -ALERT_INTERVAL_SECONDS) < ALERT_INTERVAL_SECONDS:
        return
    app.bot_data["last_alert_at"] = now
    for admin_id in settings.admin_ids:
        try:
            await app.bot.send_message(admin_id, text, parse_mode=ParseMode.HTML)
        except TelegramError as exc:  # admin never started the bot, blocked it, etc.
            log.warning("Could not alert admin %s: %s", admin_id, exc)


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    log.error("Unhandled exception", exc_info=context.error)
    context.application.bot_data["store"].stats.errors += 1
    user_id = None
    if isinstance(update, Update):
        user_id = update.effective_user.id if update.effective_user else None
        if update.effective_message:
            try:
                await update.effective_message.reply_text("Something went wrong. Please try again.")
            except Exception:  # noqa: BLE001 - never let the error handler raise
                pass
    err = context.error
    detail = html.escape(f"{type(err).__name__}: {err}")[:500]
    try:
        await notify_admins(
            context.application, f"⚠️ <b>Bot error</b>\nUser: <code>{user_id}</code>\n<code>{detail}</code>"
        )
    except Exception:  # noqa: BLE001
        log.exception("Failed to send admin alert")


def save_state(app: Application) -> None:
    try:
        if app.bot_data["store"].save():
            log.debug("State saved")
    except OSError as exc:
        log.error("Failed to save state: %s", exc)


async def _autosave(app: Application) -> None:
    while True:
        await asyncio.sleep(SAVE_INTERVAL_SECONDS)
        save_state(app)


async def post_init(app: Application) -> None:
    if app.bot_data["store"].path is not None:
        app.bot_data["autosave_task"] = asyncio.create_task(_autosave(app))
    await app.bot.set_my_commands(USER_COMMANDS)
    for admin_id in app.bot_data["settings"].admin_ids:
        try:
            await app.bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(admin_id))
        except TelegramError as exc:
            log.warning("Could not set admin commands for %s (has it started the bot?): %s", admin_id, exc)


async def post_shutdown(app: Application) -> None:
    task = app.bot_data.pop("autosave_task", None)
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    save_state(app)
    await app.bot_data["provider"].close()


def build_app(settings: Settings) -> Application:
    builder = (
        Application.builder().token(settings.bot_token).post_init(post_init).post_shutdown(post_shutdown)
    )
    if settings.persistence:
        data_dir = Path(settings.data_dir)
        try:
            data_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigError(f"DATA_DIR {data_dir} is not writable: {exc}") from exc
        store = StateStore(data_dir / STATE_FILE)
        store.load()
        # Only user_data (search sessions) goes in the pickle; bot_data holds live
        # objects (provider, settings) and is rebuilt on every start.
        builder = builder.persistence(
            PicklePersistence(
                filepath=data_dir / SESSIONS_FILE,
                store_data=PersistenceInput(
                    bot_data=False, chat_data=False, user_data=True, callback_data=False
                ),
                update_interval=SAVE_INTERVAL_SECONDS,
            )
        )
    else:
        store = StateStore(None)
    app = builder.build()
    app.bot_data["settings"] = settings
    app.bot_data["provider"] = get_provider(settings)
    app.bot_data["store"] = store
    app.bot_data["access"] = AccessPolicy(settings, store)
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
        if not settings.admin_ids:
            log.warning("ADMIN_IDS is empty: /stats and /health are disabled and no error alerts are sent")
        log.info("Access mode: %s, %d admin(s)", settings.access_mode, len(settings.admin_ids))
        log.info("Persistence: %s", f"on ({settings.data_dir}/)" if settings.persistence else "off")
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
