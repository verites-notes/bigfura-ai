"""Заявки менеджеру: оформление корзины, подбор по VIN, вопрос менеджеру.

Сценарий: [VIN] → имя → телефон → магазин → комментарий → подтверждение → отправка в чат менеджеров.
"""
from __future__ import annotations

import logging
import re

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from bot.common import show
from bot.states import LeadStates
from bot.ui import cards, keyboards, texts
from bot.ui.callbacks import CartCb, LeadCb, StoreCb
from config import settings
from db.models import Lead
from db.repo import Repo

router = Router(name="lead")
log = logging.getLogger(__name__)

VIN_RE = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")  # VIN без I, O, Q
PHONE_RE = re.compile(r"^\+?\d{10,15}$")


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"[^\d+]", "", raw or "")
    if digits.startswith("8") and len(digits) == 11:
        digits = "+7" + digits[1:]
    elif digits.startswith("7") and len(digits) == 11:
        digits = "+" + digits
    return digits if PHONE_RE.match(digits) else None


async def _begin(event: Message | CallbackQuery, state: FSMContext, kind: str) -> None:
    await state.clear()
    await state.update_data(lead_kind=kind)
    msg = event.message if isinstance(event, CallbackQuery) else event
    if kind == "vin":
        await state.set_state(LeadStates.vin)
        await msg.answer(texts.VIN_PROMPT, reply_markup=keyboards.cancel_reply_kb())
    else:
        await state.set_state(LeadStates.name)
        await msg.answer(texts.ASK_NAME, reply_markup=keyboards.cancel_reply_kb())


async def start_vin(event: Message | CallbackQuery, state: FSMContext) -> None:
    await _begin(event, state, "vin")


@router.callback_query(CartCb.filter(F.action == "checkout"))
async def checkout(cb: CallbackQuery, state: FSMContext, repo: Repo) -> None:
    if not await repo.cart_list(cb.from_user.id):
        await cb.answer(texts.CART_EMPTY[:190] if "<" not in texts.CART_EMPTY else "Корзина пуста", show_alert=True)
        return
    await cb.answer()
    await _begin(cb, state, "order")


@router.callback_query(F.data == "lead_question")
async def question(cb: CallbackQuery, state: FSMContext) -> None:
    await cb.answer()
    await _begin(cb, state, "question")


# ---------- отмена на любом шаге ----------
@router.message(LeadStates(), F.text == keyboards.CANCEL_TEXT)
async def cancel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.LEAD_CANCELLED, reply_markup=keyboards.main_menu_reply())


# ---------- шаги ----------
@router.message(LeadStates.vin, F.text)
async def step_vin(message: Message, state: FSMContext) -> None:
    vin = re.sub(r"\s", "", message.text).upper()
    if not VIN_RE.match(vin):
        await message.answer(texts.VIN_INVALID)
        return
    await state.update_data(vin=vin)
    await message.answer(texts.VIN_ACCEPTED)
    await state.set_state(LeadStates.name)
    await message.answer(texts.ASK_NAME, reply_markup=keyboards.cancel_reply_kb())


@router.message(LeadStates.name, F.text)
async def step_name(message: Message, state: FSMContext) -> None:
    name = message.text.strip()[:64]
    if len(name) < 2:
        await message.answer(texts.ASK_NAME)
        return
    await state.update_data(name=name)
    await state.set_state(LeadStates.phone)
    await message.answer(texts.ASK_PHONE, reply_markup=keyboards.phone_request_kb())


@router.message(LeadStates.phone, F.contact | F.text)
async def step_phone(message: Message, state: FSMContext) -> None:
    raw = message.contact.phone_number if message.contact else message.text
    phone = normalize_phone(raw)
    if not phone:
        await message.answer(texts.PHONE_INVALID, reply_markup=keyboards.phone_request_kb())
        return
    await state.update_data(phone=phone)
    await state.set_state(LeadStates.store)
    await message.answer("✅", reply_markup=ReplyKeyboardRemove())
    await message.answer(texts.ASK_STORE, reply_markup=keyboards.store_choice_kb())


@router.callback_query(LeadStates.store, StoreCb.filter())
async def step_store(cb: CallbackQuery, callback_data: StoreCb, state: FSMContext) -> None:
    store = texts.STORES.get(callback_data.store, (callback_data.store,))[0]
    await state.update_data(store=store)
    await state.set_state(LeadStates.comment)
    await cb.answer()
    await cb.message.answer(texts.ASK_COMMENT, reply_markup=keyboards.cancel_reply_kb())


@router.message(LeadStates.comment, F.text)
async def step_comment(message: Message, state: FSMContext, repo: Repo) -> None:
    comment = message.text.strip()
    data = await state.get_data()
    if comment in {"-", "—", "нет", "Нет"}:
        comment = ""
    if data.get("lead_kind") == "question" and not comment:
        await message.answer(texts.ASK_COMMENT)
        return
    await state.update_data(comment=comment[:1000])
    await state.set_state(LeadStates.confirm)
    lead = await _build_lead(message.from_user, await state.get_data(), repo)
    await message.answer("👌", reply_markup=keyboards.main_menu_reply())
    await message.answer(cards.lead_preview(lead), reply_markup=keyboards.lead_confirm_kb())


async def _build_lead(user, data: dict, repo: Repo) -> Lead:
    kind = data.get("lead_kind", "order")
    items = await repo.cart_list(user.id) if kind == "order" else []
    return Lead(
        user_id=user.id, username=user.username or "", name=data.get("name", ""), phone=data.get("phone", ""),
        store=data.get("store", ""), kind=kind, comment=data.get("comment", ""), items=items,
        vin=data.get("vin", ""),
    )


@router.callback_query(LeadStates.confirm, LeadCb.filter())
async def step_confirm(cb: CallbackQuery, callback_data: LeadCb, state: FSMContext, repo: Repo, bot: Bot):
    await cb.answer()
    action = callback_data.action
    if action == "cancel":
        await state.clear()
        await show(cb, texts.LEAD_CANCELLED, keyboards.home_inline())
        return
    if action == "edit":
        kind = (await state.get_data()).get("lead_kind", "order")
        await _begin(cb, state, kind)
        return

    data = await state.get_data()
    lead = await _build_lead(cb.from_user, data, repo)
    lead_id = await repo.save_lead(cb.from_user.id, lead.kind, {
        "name": lead.name, "phone": lead.phone, "store": lead.store, "comment": lead.comment, "vin": lead.vin,
        "items": [{"id": i.product.id, "article": i.product.article, "name": i.product.name, "qty": i.qty}
                  for i in lead.items],
    })
    if settings.manager_chat_id:
        try:
            await bot.send_message(settings.manager_chat_id, cards.lead_manager_message(lead, lead_id),
                                   disable_web_page_preview=True)
        except Exception:  # noqa: BLE001
            log.exception("failed to deliver lead %s to managers", lead_id)
    else:
        log.warning("MANAGER_CHAT_ID не задан — заявка #%s сохранена только в БД", lead_id)
    if lead.kind == "order":
        await repo.cart_clear(cb.from_user.id)
    await state.clear()
    await show(cb, texts.LEAD_SENT, keyboards.home_inline())


@router.callback_query(LeadStates.confirm)
@router.callback_query(LeadStates.store)
async def stale_callbacks(cb: CallbackQuery) -> None:
    """Защита от нажатий старых кнопок во время оформления."""
    await cb.answer()
