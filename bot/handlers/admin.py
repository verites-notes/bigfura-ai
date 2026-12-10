"""Админ-панель: статистика и ручной переобход каталога."""
from __future__ import annotations

import asyncio

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot import sync
from bot.ui import cards, keyboards
from bot.ui.callbacks import AdminCb
from config import settings
from db.repo import Repo

router = Router(name="admin")


def is_admin(user_id: int) -> bool:
    return user_id in settings.admin_ids


@router.message(Command("admin"), F.from_user.id.func(is_admin))
async def cmd_admin(message: Message, repo: Repo) -> None:
    await message.answer(cards.stats_text(await repo.stats()), reply_markup=keyboards.admin_kb())


@router.callback_query(AdminCb.filter(), F.from_user.id.func(is_admin))
async def on_admin(cb: CallbackQuery, callback_data: AdminCb, repo: Repo, bot: Bot) -> None:
    if callback_data.action == "stats":
        await cb.answer()
        await cb.message.answer(cards.stats_text(await repo.stats()), reply_markup=keyboards.admin_kb())
        return
    if sync.is_running():
        await cb.answer("Переобход уже идёт ⏳", show_alert=True)
        return
    await cb.answer("Запускаю переобход каталога…")
    chat_id = cb.message.chat.id

    async def job() -> None:
        try:
            res = await sync.sync_catalog(repo, bot)
            if res:
                await bot.send_message(
                    chat_id,
                    f"✅ Каталог обновлён: страниц {res.pages_fetched}, товаров {res.products_saved}, "
                    f"ошибок {res.errors}, снова в наличии {len(res.back_in_stock)}, {res.duration_s:.0f} с.",
                )
        except Exception as e:  # noqa: BLE001
            await bot.send_message(chat_id, f"❌ Ошибка переобхода: {e}")

    asyncio.create_task(job())
