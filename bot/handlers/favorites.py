"""Избранное и сравнение товаров."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.common import PAGE_SIZE, pages_count, show
from bot.ui import cards, keyboards, texts
from bot.ui.callbacks import CompareCb, PageCb
from db.repo import Repo

router = Router(name="favorites")


async def show_favorites(event: Message | CallbackQuery, repo: Repo, user_id: int, page: int = 0) -> None:
    items = await repo.list_favorites(user_id)
    if not items:
        await show(event, texts.FAV_EMPTY, keyboards.home_inline())
        return
    pages = pages_count(len(items))
    page = min(max(0, page), pages - 1)
    chunk = items[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]
    await show(
        event,
        cards.search_results_text("⭐ Избранное", chunk, len(items), page, pages),
        keyboards.favorites_kb(chunk, page, pages),
    )


@router.callback_query(PageCb.filter(F.kind == "fav"))
async def fav_page(cb: CallbackQuery, callback_data: PageCb, repo: Repo) -> None:
    await cb.answer()
    await show_favorites(cb, repo, cb.from_user.id, callback_data.page)


async def show_compare(event: Message | CallbackQuery, repo: Repo, user_id: int) -> None:
    items = await repo.list_compare(user_id)
    if not items:
        await show(event, texts.COMPARE_EMPTY, keyboards.home_inline())
        return
    if len(items) < 2:
        await show(event, texts.COMPARE_NEED_MORE, keyboards.compare_kb(items))
        return
    await show(event, cards.compare_text(items), keyboards.compare_kb(items))


@router.callback_query(CompareCb.filter())
async def on_compare(cb: CallbackQuery, callback_data: CompareCb, repo: Repo) -> None:
    await cb.answer()
    if callback_data.action == "clear":
        await repo.clear_compare(cb.from_user.id)
    await show_compare(cb, repo, cb.from_user.id)
