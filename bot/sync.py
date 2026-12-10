"""Синхронизация каталога с сайтом и уведомления «товар снова в наличии»."""
from __future__ import annotations

import asyncio
import logging

from aiogram import Bot

from bot.common import product_markup
from bot.ui import cards
from catalog.crawler import CrawlResult, crawl
from config import settings
from db.repo import Repo

log = logging.getLogger(__name__)
_lock = asyncio.Lock()


def is_running() -> bool:
    return _lock.locked()


async def sync_catalog(repo: Repo, bot: Bot | None = None, limit: int | None = None) -> CrawlResult | None:
    """Переобход каталога; одновременно идёт не больше одного."""
    if _lock.locked():
        return None
    async with _lock:
        log.info("catalog sync started")
        result = await crawl(repo, limit=limit, rps=settings.crawl_rps)
        log.info("catalog sync done: %s", result)
        if bot:
            await notify_back_in_stock(repo, bot, result.back_in_stock)
        return result


async def notify_back_in_stock(repo: Repo, bot: Bot, product_ids: list[int]) -> int:
    sent = 0
    for pid in product_ids:
        p = await repo.get_product(pid)
        if not p:
            continue
        for uid in await repo.pop_subscribers(pid):
            try:
                await bot.send_message(uid, cards.back_in_stock_text(p),
                                       reply_markup=await product_markup(repo, uid, p))
                sent += 1
            except Exception as e:  # noqa: BLE001 — пользователь мог заблокировать бота
                log.info("notify %s failed: %s", uid, e)
            await asyncio.sleep(0.05)  # лимиты Telegram
    return sent
