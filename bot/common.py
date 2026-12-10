"""Общие помощники для хендлеров: безопасная отправка/редактирование, показ карточки товара."""
from __future__ import annotations

import logging
import math

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from bot.ui import cards, keyboards
from db.models import Product
from db.repo import Repo

log = logging.getLogger(__name__)
PAGE_SIZE = 8


def pages_count(total: int, size: int = PAGE_SIZE) -> int:
    return max(1, math.ceil(total / size))


async def show(event: Message | CallbackQuery, text: str, kb: InlineKeyboardMarkup | None = None) -> None:
    """Для callback — редактирует текущее текстовое сообщение (или шлёт новое, если это фото),
    для Message — отправляет новое."""
    if isinstance(event, CallbackQuery):
        msg = event.message
        if msg and msg.text is not None:
            try:
                await msg.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
                return
            except TelegramBadRequest as e:
                if "message is not modified" in str(e):
                    return
                log.debug("edit failed, sending new: %s", e)
        if msg:
            await msg.answer(text, reply_markup=kb, disable_web_page_preview=True)
        return
    await event.answer(text, reply_markup=kb, disable_web_page_preview=True)


async def product_markup(repo: Repo, user_id: int, p: Product) -> InlineKeyboardMarkup:
    return keyboards.product_card_kb(
        p,
        is_fav=await repo.is_favorite(user_id, p.id),
        in_compare=any(x.id == p.id for x in await repo.list_compare(user_id)),
        is_sub=await repo.is_subscribed(user_id, p.id),
    )


async def send_product_card(bot: Bot, chat_id: int, user_id: int, repo: Repo, p: Product) -> None:
    caption = cards.product_caption(p)
    kb = await product_markup(repo, user_id, p)
    if p.image_url:
        try:
            await bot.send_photo(chat_id, p.image_url, caption=caption, reply_markup=kb)
            return
        except TelegramBadRequest as e:
            log.info("photo failed for %s: %s", p.url, e)
    await bot.send_message(chat_id, caption, reply_markup=kb, disable_web_page_preview=True)


async def refresh_product_markup(cb: CallbackQuery, repo: Repo, p: Product) -> None:
    try:
        await cb.message.edit_reply_markup(reply_markup=await product_markup(repo, cb.from_user.id, p))
    except TelegramBadRequest:
        pass
