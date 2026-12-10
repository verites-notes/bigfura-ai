"""Точка входа: python -m bot.main"""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from ai.assistant import Assistant
from bot import sync
from bot.handlers import admin, ai_chat, cart, catalog, favorites, lead, search, start
from bot.middlewares import UserMiddleware
from bot.ui import texts
from config import settings
from db.repo import Repo

log = logging.getLogger("bigfura")


def build_dispatcher(repo: Repo, assistant: Assistant) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp["repo"] = repo
    dp["assistant"] = assistant
    dp.message.outer_middleware(UserMiddleware(repo))
    dp.callback_query.outer_middleware(UserMiddleware(repo))
    # Порядок важен: сценарии с состояниями и меню — раньше «свободного текста» в search
    routers = [admin.router, start.router, lead.router, ai_chat.router, catalog.router,
               cart.router, favorites.router, search.router]
    for r in routers:  # роутеры — модульные синглтоны; позволяем собрать диспетчер повторно (тесты)
        r._parent_router = None
    dp.include_routers(*routers)
    return dp


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.bot_token:
        raise SystemExit("BOT_TOKEN не задан (см. .env.example)")

    repo = await Repo(settings.db_path).connect()
    assistant = Assistant(repo, settings.anthropic_api_key, settings.anthropic_model, settings.ai_history_limit)
    if not assistant.enabled:
        log.warning("ANTHROPIC_API_KEY не задан — AI-ассистент отключён, работает только поиск")

    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(repo, assistant)
    await bot.set_my_commands([BotCommand(command=c, description=d) for c, d in texts.BOT_COMMANDS])

    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(sync.sync_catalog, "cron", hour=settings.crawl_hour, minute=7, args=[repo, bot])
    scheduler.start()

    if await repo.count_products() == 0:
        log.info("каталог пуст — запускаю первичную загрузку в фоне")
        asyncio.create_task(sync.sync_catalog(repo, bot))

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        scheduler.shutdown(wait=False)
        await repo.close()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
