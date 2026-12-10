"""Корзина-заявка."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot.common import show
from bot.ui import cards, keyboards, texts
from bot.ui.callbacks import CartCb
from db.repo import Repo

router = Router(name="cart")


async def show_cart(event: Message | CallbackQuery, repo: Repo, user_id: int) -> None:
    items = await repo.cart_list(user_id)
    if not items:
        await show(event, texts.CART_EMPTY, keyboards.home_inline())
        return
    await show(event, cards.cart_text(items), keyboards.cart_kb(items))


@router.callback_query(CartCb.filter(F.action.in_({"inc", "dec", "del", "clear", "show"})))
async def on_cart(cb: CallbackQuery, callback_data: CartCb, repo: Repo) -> None:
    uid, pid, action = cb.from_user.id, callback_data.pid, callback_data.action
    if action == "clear":
        await repo.cart_clear(uid)
    elif action in {"inc", "dec", "del"}:
        items = {i.product.id: i.qty for i in await repo.cart_list(uid)}
        qty = items.get(pid, 0)
        new_qty = {"inc": qty + 1, "dec": qty - 1, "del": 0}[action]
        await repo.cart_set_qty(uid, pid, min(new_qty, 999))
    await cb.answer()
    await show_cart(cb, repo, uid)
