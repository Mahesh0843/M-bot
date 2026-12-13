"""Access control: a gate that runs before every other handler."""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable

from telegram import Update
from telegram.ext import ApplicationHandlerStop, ContextTypes

from handlers.common import get_access, get_stats

log = logging.getLogger(__name__)

# Commands anyone may use even when the bot is private (so they can find their ID).
OPEN_COMMANDS = frozenset({"/whoami"})

BLOCKED_TEXT = "🚫 You don't have access to this bot."
PRIVATE_TEXT = (
    "🔒 This bot is private.\nYour Telegram ID is <code>{uid}</code>; send it to the bot admin to get access."
)


def _command(update: Update) -> str | None:
    msg = update.effective_message
    text = msg.text if msg else None
    if not text or not text.startswith("/"):
        return None
    return text.split()[0].split("@")[0].lower()


async def access_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Registered in group -1. Raises ApplicationHandlerStop to block an update."""
    get_stats(context).updates += 1
    access = get_access(context)
    user = update.effective_user
    uid = user.id if user else None

    if access.is_allowed(uid):
        get_stats(context).users.add(uid)
        return
    if uid is None:
        raise ApplicationHandlerStop  # channel posts etc.: ignore silently
    if _command(update) in OPEN_COMMANDS:
        return

    stats = get_stats(context)
    stats.denied += 1
    stats.denied_users.add(uid)
    log.info("Denied update from user %s", uid)
    blocked = access.is_blocked(uid)
    if update.callback_query:
        await update.callback_query.answer(
            BLOCKED_TEXT if blocked else "🔒 This bot is private.", show_alert=True
        )
    elif update.effective_message:
        await update.effective_message.reply_html(BLOCKED_TEXT if blocked else PRIVATE_TEXT.format(uid=uid))
    raise ApplicationHandlerStop


Handler = Callable[[Update, ContextTypes.DEFAULT_TYPE], Awaitable[None]]


def admin_only(func: Handler) -> Handler:
    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        user = update.effective_user
        if not get_access(context).is_admin(user.id if user else None):
            if update.effective_message:
                await update.effective_message.reply_text("This command is for admins only.")
            return
        await func(update, context)

    return wrapper
