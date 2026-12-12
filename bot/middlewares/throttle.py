import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject


class ThrottleMiddleware(BaseMiddleware):
    """Drops updates from a user who sends them faster than `rate` seconds apart."""

    def __init__(self, rate: float):
        self.rate = rate
        self._last: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        if user:
            now = time.monotonic()
            if now - self._last.get(user.id, 0) < self.rate:
                if isinstance(event, CallbackQuery):
                    await event.answer("Slow down a little 🙂")
                return None
            self._last[user.id] = now
            if len(self._last) > 10_000:
                cutoff = now - 60
                self._last = {k: v for k, v in self._last.items() if v > cutoff}
        return await handler(event, data)
