from __future__ import annotations

from telegram import Update
from telegram.ext import ContextTypes

HELP_TEXT = (
    "Send me a movie name and I'll search for it.\n\n"
    "• Tap a title to see the available options.\n"
    "• Use ◀ Prev / Next ▶ to page through results.\n\n"
    "Commands: /start, /help, /whoami"
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    name = update.effective_user.first_name if update.effective_user else "there"
    await update.message.reply_text(f"Hi {name}! 👋\n\n{HELP_TEXT}")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT)
