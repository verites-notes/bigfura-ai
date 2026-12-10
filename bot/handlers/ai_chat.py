"""Режим AI-ассистента: свободный диалог с Claude и подбором товаров из каталога."""
from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.chat_action import ChatActionSender

from ai.assistant import Assistant, AssistantError
from bot.common import show
from bot.states import AiStates
from bot.ui import keyboards, texts
from bot.ui.callbacks import ProductCb

router = Router(name="ai")
log = logging.getLogger(__name__)
_locks: dict[int, asyncio.Lock] = {}


async def enter(event: Message | CallbackQuery, state: FSMContext, assistant: Assistant) -> None:
    msg = event.message if isinstance(event, CallbackQuery) else event
    if not assistant.enabled:
        await msg.answer(texts.AI_DISABLED, reply_markup=keyboards.home_inline())
        return
    await state.set_state(AiStates.chat)
    await msg.answer(texts.AI_INTRO, reply_markup=keyboards.ai_mode_reply())


async def answer(
    message: Message, state: FSMContext, assistant: Assistant, text: str, context_product_id: int | None = None,
    user_id: int | None = None,
) -> None:
    """Задать вопрос ассистенту и показать ответ с кнопками найденных товаров."""
    uid = user_id or message.from_user.id
    lock = _locks.setdefault(uid, asyncio.Lock())
    if lock.locked():
        await message.answer(texts.AI_THINKING)
        return
    async with lock:
        await state.set_state(AiStates.chat)
        async with ChatActionSender.typing(bot=message.bot, chat_id=message.chat.id):
            try:
                reply = await assistant.ask(uid, text, context_product_id=context_product_id)
            except AssistantError as e:
                log.warning("AI error: %s", e)
                await message.answer(texts.AI_ERROR, reply_markup=keyboards.home_inline())
                return
        products = await assistant.repo.get_products(reply.product_ids) if reply.product_ids else []
        try:
            await message.answer(reply.text, reply_markup=keyboards.ai_answer_kb(products, reply.wants_manager),
                                 disable_web_page_preview=True)
        except Exception:  # noqa: BLE001 — на случай невалидной разметки отправим без HTML
            log.exception("send AI answer failed, retry as plain text")
            with contextlib.suppress(Exception):
                await message.answer(reply.text, parse_mode=None, reply_markup=keyboards.ai_answer_kb(products, reply.wants_manager))


@router.message(AiStates.chat, F.text == keyboards.AI_RESET_TEXT)
async def reset_text(message: Message, assistant: Assistant) -> None:
    assistant.reset(message.from_user.id)
    await message.answer(texts.AI_INTRO, reply_markup=keyboards.ai_mode_reply())


@router.callback_query(F.data == "ai_reset")
async def reset_cb(cb: CallbackQuery, state: FSMContext, assistant: Assistant) -> None:
    assistant.reset(cb.from_user.id)
    await cb.answer()
    await enter(cb, state, assistant)


@router.message(AiStates.chat, F.text == keyboards.AI_EXIT_TEXT)
async def exit_ai(message: Message, state: FSMContext) -> None:
    await state.set_state(None)
    await message.answer(texts.welcome(message.from_user.first_name or ""), reply_markup=keyboards.main_menu_reply())
    await message.answer(getattr(texts, "HOME_PROMPT", "Выберите раздел 👇"), reply_markup=keyboards.home_inline())


@router.message(AiStates.chat, F.text & ~F.text.startswith("/"))
async def chat(message: Message, state: FSMContext, assistant: Assistant) -> None:
    await answer(message, state, assistant, message.text.strip())


@router.callback_query(ProductCb.filter(F.action == "ask"))
async def ask_about_product(cb: CallbackQuery, callback_data: ProductCb, state: FSMContext, assistant: Assistant):
    await cb.answer()
    if not assistant.enabled:
        await cb.message.answer(texts.AI_DISABLED)
        return
    await state.set_state(AiStates.chat)
    await cb.message.answer(texts.AI_INTRO, reply_markup=keyboards.ai_mode_reply())
    await answer(
        cb.message, state, assistant,
        "Расскажи об этом товаре: для чего он, на что обратить внимание при выборе и есть ли аналоги в каталоге.",
        context_product_id=callback_data.pid, user_id=cb.from_user.id,
    )
