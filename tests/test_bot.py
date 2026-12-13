from types import SimpleNamespace
from unittest.mock import AsyncMock

from telegram.ext import TypeHandler

import bot


def fake_app(settings):
    return SimpleNamespace(bot=SimpleNamespace(send_message=AsyncMock()), bot_data={"settings": settings})


async def test_notify_admins_rate_limited(settings_factory):
    app = fake_app(settings_factory(admin_ids=frozenset({1, 2})))
    await bot.notify_admins(app, "boom")
    await bot.notify_admins(app, "boom again")  # within the interval: suppressed
    assert sorted(c.args[0] for c in app.bot.send_message.await_args_list) == [1, 2]


async def test_notify_admins_disabled(settings_factory):
    app = fake_app(settings_factory(admin_ids=frozenset({1}), admin_alerts=False))
    await bot.notify_admins(app, "boom")
    app.bot.send_message.assert_not_awaited()


def test_build_app_registers_access_gate_first(settings_factory):
    app = bot.build_app(settings_factory(bot_token="1:x", persistence=False))
    assert min(app.handlers) == -1
    assert isinstance(app.handlers[-1][0], TypeHandler)
    assert app.bot_data["store"].path is None
    assert app.persistence is None
