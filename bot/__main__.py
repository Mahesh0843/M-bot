import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from bot.config import Settings
from bot.handlers import details, discover, inline, search, start, watchlist
from bot.middlewares.throttle import ThrottleMiddleware
from bot.middlewares.user import UserMiddleware
from bot.services.tmdb import TMDBClient
from bot.storage.db import Database

log = logging.getLogger("bot")

COMMANDS = [
    BotCommand(command="start", description="Welcome & help"),
    BotCommand(command="trending", description="Trending this week"),
    BotCommand(command="upcoming", description="Upcoming movies in your region"),
    BotCommand(command="lang", description="Popular movies by language"),
    BotCommand(command="watchlist", description="Your saved titles"),
    BotCommand(command="region", description="Change your country"),
]


def build_dispatcher(settings: Settings, db: Database, tmdb: TMDBClient) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp["db"] = db
    dp["tmdb"] = tmdb

    throttle = ThrottleMiddleware(settings.throttle_seconds)
    user_mw = UserMiddleware(db, settings.default_region, settings.default_lang)
    # Throttle first so spam never touches the database.
    dp.message.outer_middleware(throttle)
    dp.callback_query.outer_middleware(throttle)
    for observer in (dp.message, dp.callback_query, dp.inline_query):
        observer.outer_middleware(user_mw)

    # search.router catches all plain text, so it must be included last.
    dp.include_routers(
        start.router, discover.router, watchlist.router,
        details.router, inline.router, search.router,
    )
    return dp


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = Settings()

    db = Database(settings.db_path)
    await db.connect()
    await db.cache_purge()
    tmdb = TMDBClient(settings.tmdb_api_key, db=db)

    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(settings, db, tmdb)
    await bot.set_my_commands(COMMANDS)

    try:
        if settings.webhook_url:
            await run_webhook(bot, dp, settings)
        else:
            await bot.delete_webhook(drop_pending_updates=True)
            log.info("Starting long polling")
            await dp.start_polling(bot)
    finally:
        await tmdb.close()
        await db.close()
        await bot.session.close()


async def run_webhook(bot: Bot, dp: Dispatcher, settings: Settings) -> None:
    from aiohttp import web
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application

    await bot.set_webhook(
        settings.webhook_url.rstrip("/") + settings.webhook_path,
        secret_token=settings.webhook_secret or None,
        drop_pending_updates=True,
    )
    app = web.Application()
    SimpleRequestHandler(dp, bot, secret_token=settings.webhook_secret or None).register(
        app, path=settings.webhook_path
    )
    setup_application(app, dp, bot=bot)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, settings.web_host, settings.web_port).start()
    log.info("Webhook server listening on %s:%s", settings.web_host, settings.web_port)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
