"""Поиск по артикулу/названию, карточка товара и действия с ней."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from ai.assistant import Assistant
from bot.common import PAGE_SIZE, pages_count, refresh_product_markup, send_product_card, show
from bot.states import SearchStates
from bot.ui import cards, keyboards, texts
from bot.ui.callbacks import PageCb, ProductCb
from db.repo import Repo
from db.textutil import looks_like_article

router = Router(name="search")


async def ask_query(event: Message | CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SearchStates.query)
    await show(event, texts.SEARCH_PROMPT)


async def run_search(event: Message | CallbackQuery, repo: Repo, query: str, page: int = 0) -> int:
    items, total = await repo.search(query, limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    if not total:
        await show(event, texts.not_found(query), keyboards.home_inline())
        return 0
    pages = pages_count(total)
    await show(
        event,
        cards.search_results_text(query, items, total, page, pages),
        keyboards.search_results_kb(items, page, pages, kind="search"),
    )
    return total


@router.message(SearchStates.query, F.text)
async def on_query(message: Message, state: FSMContext, repo: Repo) -> None:
    query = message.text.strip()
    await state.update_data(search_query=query)
    await state.set_state(None)
    await message.bot.send_chat_action(message.chat.id, "typing")
    await run_search(message, repo, query)


@router.callback_query(PageCb.filter(F.kind == "search"))
async def on_page(cb: CallbackQuery, callback_data: PageCb, state: FSMContext, repo: Repo) -> None:
    query = (await state.get_data()).get("search_query")
    await cb.answer()
    if not query:
        await show(cb, texts.SEARCH_PROMPT)
        await state.set_state(SearchStates.query)
        return
    await run_search(cb, repo, query, max(0, callback_data.page))


# ---------- карточка товара ----------
@router.callback_query(ProductCb.filter(F.action == "open"))
async def open_product(cb: CallbackQuery, callback_data: ProductCb, repo: Repo, bot: Bot) -> None:
    p = await repo.get_product(callback_data.pid)
    if not p:
        await cb.answer(texts.ERROR_GENERIC, show_alert=True)
        return
    await cb.answer()
    await send_product_card(bot, cb.message.chat.id, cb.from_user.id, repo, p)


@router.callback_query(ProductCb.filter(F.action.in_({"fav", "cmp", "sub"})))
async def toggle_list(cb: CallbackQuery, callback_data: ProductCb, repo: Repo) -> None:
    p = await repo.get_product(callback_data.pid)
    if not p:
        await cb.answer(texts.ERROR_GENERIC, show_alert=True)
        return
    uid = cb.from_user.id
    if callback_data.action == "fav":
        on = await repo.toggle_favorite(uid, p.id)
        await cb.answer(texts.FAV_ON if on else texts.FAV_OFF)
    elif callback_data.action == "cmp":
        on = await repo.toggle_compare(uid, p.id)
        await cb.answer(texts.CMP_ON if on else texts.CMP_OFF)
    else:
        on = await repo.toggle_subscription(uid, p.id)
        await cb.answer(texts.SUB_ON if on else texts.SUB_OFF, show_alert=on)
    await refresh_product_markup(cb, repo, p)


@router.callback_query(ProductCb.filter(F.action == "cart"))
async def add_to_cart(cb: CallbackQuery, callback_data: ProductCb, repo: Repo) -> None:
    p = await repo.get_product(callback_data.pid)
    if not p:
        await cb.answer(texts.ERROR_GENERIC, show_alert=True)
        return
    qty = await repo.cart_add(cb.from_user.id, p.id)
    await cb.answer(_plain(texts.cart_added(p.name, qty)))


@router.callback_query(ProductCb.filter(F.action == "analogs"))
async def analogs(cb: CallbackQuery, callback_data: ProductCb, repo: Repo) -> None:
    p = await repo.get_product(callback_data.pid)
    items = await repo.find_analogs(callback_data.pid, limit=PAGE_SIZE) if p else []
    await cb.answer()
    if not items:
        await cb.message.answer(texts.not_found(p.name if p else ""), reply_markup=keyboards.home_inline())
        return
    title = f"Похожие и аналоги: {p.name}"
    await cb.message.answer(
        cards.search_results_text(title, items, len(items), 0, 1),
        reply_markup=keyboards.search_results_kb(items, 0, 1, kind="analogs"),
        disable_web_page_preview=True,
    )


def _plain(html_text: str) -> str:
    """Всплывающие уведомления callback не поддерживают HTML."""
    import html
    import re

    return html.unescape(re.sub(r"<[^>]+>", "", html_text))[:190]


# ---------- свободный текст вне сценариев ----------
@router.message(StateFilter(None), F.text & ~F.text.startswith("/"))
async def free_text(message: Message, state: FSMContext, repo: Repo, assistant: Assistant) -> None:
    """Текст без активного сценария: артикул -> поиск; иначе пробуем поиск, а если пусто — AI."""
    from bot.handlers import ai_chat

    query = message.text.strip()
    if looks_like_article(query) or len(query.split()) <= 3:
        await state.update_data(search_query=query)
        items, total = await repo.search(query, limit=1)
        if total or not assistant.enabled:
            await run_search(message, repo, query)
            return
    if assistant.enabled:
        await ai_chat.answer(message, state, assistant, query)
    else:
        await state.update_data(search_query=query)
        await run_search(message, repo, query)
