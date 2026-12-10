"""Старт, главное меню, помощь, контакты. Маршрутизация кнопок меню по разделам."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from ai.assistant import Assistant
from bot.common import show
from bot.ui import keyboards, texts
from bot.ui.callbacks import MenuCb
from db.repo import Repo

router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.welcome(message.from_user.first_name or ""), reply_markup=keyboards.main_menu_reply())
    await message.answer(getattr(texts, "HOME_PROMPT", "Выберите раздел 👇"), reply_markup=keyboards.home_inline())


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(texts.HELP, reply_markup=keyboards.home_inline(), disable_web_page_preview=True)


@router.message(Command("contacts"))
async def cmd_contacts(message: Message) -> None:
    await message.answer(texts.CONTACTS, reply_markup=keyboards.contacts_kb(), disable_web_page_preview=True)


@router.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery) -> None:
    await cb.answer()


async def open_section(
    action: str, event: Message | CallbackQuery, state: FSMContext, repo: Repo, assistant: Assistant
) -> None:
    """Открывает раздел по action из MenuCb / reply-меню."""
    # импорты внутри, чтобы избежать циклов между модулями хендлеров
    from bot.handlers import ai_chat, cart, catalog, favorites, lead, search

    user_id = event.from_user.id
    if action != "ai":
        await state.set_state(None)
    if action == "home":
        await state.clear()
        await show(event, texts.welcome(event.from_user.first_name or ""), keyboards.home_inline())
    elif action == "search":
        await search.ask_query(event, state)
    elif action == "catalog":
        await catalog.show_brands(event, repo)
    elif action == "ai":
        await ai_chat.enter(event, state, assistant)
    elif action == "vin":
        await lead.start_vin(event, state)
    elif action == "fav":
        await favorites.show_favorites(event, repo, user_id)
    elif action == "compare":
        await favorites.show_compare(event, repo, user_id)
    elif action == "cart":
        await cart.show_cart(event, repo, user_id)
    elif action == "contacts":
        await show(event, texts.CONTACTS, keyboards.contacts_kb())
    elif action == "help":
        await show(event, texts.HELP, keyboards.home_inline())


@router.callback_query(MenuCb.filter())
async def menu_cb(cb: CallbackQuery, callback_data: MenuCb, state: FSMContext, repo: Repo, assistant: Assistant):
    await cb.answer()
    await open_section(callback_data.action, cb, state, repo, assistant)


@router.message(F.text.in_(keyboards.MENU_BUTTONS))
async def menu_text(message: Message, state: FSMContext, repo: Repo, assistant: Assistant):
    await open_section(keyboards.MENU_BUTTONS[message.text], message, state, repo, assistant)


# Команды-ярлыки на разделы
_COMMANDS = {"search": "search", "catalog": "catalog", "ai": "ai", "vin": "vin", "cart": "cart",
             "favorites": "fav", "compare": "compare"}


@router.message(Command(*_COMMANDS))
async def section_command(message: Message, state: FSMContext, repo: Repo, assistant: Assistant):
    cmd = message.text.split()[0].lstrip("/").split("@")[0]
    await open_section(_COMMANDS[cmd], message, state, repo, assistant)
