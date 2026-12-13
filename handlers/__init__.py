"""Telegram handlers. register() wires them onto an Application."""

from __future__ import annotations

from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

from handlers.callbacks import CALLBACK_PATTERN, on_callback, on_noop
from handlers.search import on_text
from handlers.start import help_cmd, start
from keyboards import NOOP


def register(app: Application) -> None:
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_handler(CallbackQueryHandler(on_callback, pattern=CALLBACK_PATTERN))
    app.add_handler(CallbackQueryHandler(on_noop, pattern=f"^{NOOP}$"))
