"""Навигатор каталога: Марка → Модель → Узел → Товары."""
from __future__ import annotations

from aiogram import Router
from aiogram.types import CallbackQuery, Message

from bot.common import PAGE_SIZE, pages_count, show
from bot.ui import cards, keyboards, texts
from bot.ui.callbacks import CatCb
from db.repo import Repo

router = Router(name="catalog")


async def show_brands(event: Message | CallbackQuery, repo: Repo) -> None:
    brands = await repo.list_truck_brands()
    if not brands:
        await show(event, texts.CATALOG_EMPTY, keyboards.home_inline())
        return
    await show(event, texts.CATALOG_TITLE, keyboards.catalog_brands_kb(brands))


def _pick(items: list[tuple[str, int]], idx: int) -> str | None:
    return items[idx][0] if 0 <= idx < len(items) else None


@router.callback_query(CatCb.filter())
async def on_catalog(cb: CallbackQuery, callback_data: CatCb, repo: Repo) -> None:
    await cb.answer()
    d = callback_data
    if d.level == "brands":
        await show_brands(cb, repo)
        return

    brands = await repo.list_truck_brands()
    brand = _pick(brands, d.b)
    if brand is None:  # каталог обновился, индексы устарели
        await show_brands(cb, repo)
        return

    models = await repo.list_models(brand)
    if d.level == "models":
        if not models:  # у марки нет моделей (фитинги, BPW…) — сразу товары
            await _show_items(cb, repo, d.b, -1, -1, brand, "", "", 0)
            return
        await show(cb, cards.catalog_breadcrumbs(brand), keyboards.catalog_models_kb(d.b, models))
        return

    model = _pick(models, d.m) or ""
    units = await repo.list_units(brand, model) if model else []
    if d.level == "units":
        if not model:  # «назад» из марки без моделей
            await show_brands(cb, repo)
            return
        if not units:  # у модели нет узлов — сразу товары
            await _show_items(cb, repo, d.b, d.m, -1, brand, model, "", 0)
            return
        await show(cb, cards.catalog_breadcrumbs(brand, model), keyboards.catalog_units_kb(d.b, d.m, units))
        return

    unit = _pick(units, d.u) or ""
    await _show_items(cb, repo, d.b, d.m, d.u, brand, model, unit, max(0, d.page))


async def _show_items(cb, repo: Repo, b: int, m: int, u: int, brand: str, model: str, unit: str, page: int):
    items, total = await repo.list_products(brand, model, unit, limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    pages = pages_count(total)
    crumbs = cards.catalog_breadcrumbs(*(x for x in (brand, model, unit) if x))
    text = crumbs + "\n\n" + cards.search_results_text("", items, total, page, pages) if items else crumbs
    await show(cb, text, keyboards.catalog_items_kb(items, b, m, u, page, pages))
