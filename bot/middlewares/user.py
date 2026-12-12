from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from bot.storage.db import Database


class UserMiddleware(BaseMiddleware):
    """Registers the user on first contact and injects their settings as `user_settings`."""

    def __init__(self, db: Database, default_region: str, default_lang: str):
        self.db = db
        self.default_region = default_region
        self.default_lang = default_lang

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user:
            data["user_settings"] = await self.db.ensure_user(
                user.id, self.default_region, self.default_lang
            )
        else:
            data["user_settings"] = {"region": self.default_region, "lang": self.default_lang}
        return await handler(event, data)
