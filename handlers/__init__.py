"""Telegram handlers. register() wires them onto an Application."""

from __future__ import annotations

from telegram import Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    MessageHandler,
    TypeHandler,
    filters,
)

from handlers.access import access_gate
from handlers.admin import (
    allow_cmd,
    deny_cmd,
    health_cmd,
    stats_cmd,
    unblock_cmd,
    users_cmd,
    whoami,
)
from handlers.callbacks import CALLBACK_PATTERN, on_callback, on_noop
from handlers.search import on_text
from handlers.start import help_cmd, start
from keyboards import NOOP


def register(app: Application) -> None:
    # Group -1 runs before everything else; it stops updates from users without access.
    app.add_handler(TypeHandler(Update, access_gate), group=-1)

    app.add_handler(CommandHandler("whoami", whoami))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("health", health_cmd))
    app.add_handler(CommandHandler("users", users_cmd))
    app.add_handler(CommandHandler("allow", allow_cmd))
    app.add_handler(CommandHandler("deny", deny_cmd))
    app.add_handler(CommandHandler("unblock", unblock_cmd))
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=CALLBACK_PATTERN))
    app.add_handler(CallbackQueryHandler(on_noop, pattern=f"^{NOOP}$"))
