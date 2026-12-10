"""Сквозные тесты хендлеров: настоящий Dispatcher + фейковая сессия Telegram API."""
from __future__ import annotations

import itertools
from datetime import datetime

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import TelegramMethod
from aiogram.types import CallbackQuery, Chat, Contact, Message, Update, User

from ai.assistant import Assistant, AssistantReply
from bot.main import build_dispatcher
from bot.ui import keyboards
from bot.ui.callbacks import CartCb, CatCb, LeadCb, ProductCb, StoreCb
from config import settings
from db.models import Product
from db.repo import Repo

USER = User(id=42, is_bot=False, first_name="Иван", username="ivan")
CHAT = Chat(id=42, type="private")
_ids = itertools.count(1)


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls: list[TelegramMethod] = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        name = type(method).__name__
        if name in {"SendMessage", "SendPhoto", "EditMessageText"}:
            return Message(message_id=next(_ids), date=datetime.now(), chat=CHAT,
                           text=getattr(method, "text", None) or "x")
        return True

    async def stream_content(self, *a, **kw):  # pragma: no cover
        yield b""

    async def close(self):
        pass

    def texts(self) -> list[str]:
        return [getattr(c, "text", None) or getattr(c, "caption", None) or "" for c in self.calls]


class FakeAssistant(Assistant):
    def __init__(self, repo):
        super().__init__(repo, api_key="test", model="m")
        self.asked: list[tuple] = []

    async def ask(self, user_id, text, context_product_id=None):
        self.asked.append((user_id, text, context_product_id))
        return AssistantReply(text="Рекомендую <b>колодки</b>", product_ids=[1], wants_manager=False)


@pytest.fixture
async def env():
    repo = await Repo(":memory:").connect()
    await repo.upsert_products([
        Product(url="https://bigfura.ru/a", name="Колодки тормозные DAF XF106", brand="TEXTAR", article="29087",
                truck_brand="DAF", model="DAF XF106", unit="Колодки DAF XF106", price=5400, in_stock=True),
        Product(url="https://bigfura.ru/b", name="Фитинг прямой 10x1", brand="STARTEC", article="INF1110",
                truck_brand="Фитинги"),
    ])
    session = FakeSession()
    bot = Bot("42:TEST", session=session, default=None)
    from aiogram.client.default import DefaultBotProperties
    bot = Bot("42:TEST", session=session, default=DefaultBotProperties(parse_mode="HTML"))
    assistant = FakeAssistant(repo)
    dp = build_dispatcher(repo, assistant)
    yield dp, bot, session, repo, assistant
    await repo.close()


def msg(text: str | None = None, contact: Contact | None = None) -> Update:
    return Update(update_id=next(_ids), message=Message(
        message_id=next(_ids), date=datetime.now(), chat=CHAT, from_user=USER, text=text, contact=contact))


def cb(data: str, text: str = "старое") -> Update:
    m = Message(message_id=next(_ids), date=datetime.now(), chat=CHAT, from_user=USER, text=text)
    return Update(update_id=next(_ids), callback_query=CallbackQuery(
        id=str(next(_ids)), from_user=USER, chat_instance="1", message=m, data=data))


async def feed(env, upd):
    dp, bot, session, *_ = env
    session.calls.clear()
    await dp.feed_update(bot, upd)
    return session


async def test_start_and_search(env):
    s = await feed(env, msg("/start"))
    assert any("Иван" in t for t in s.texts())
    s = await feed(env, msg("🔍 Поиск"))
    assert s.calls, "должен попросить ввести запрос"
    s = await feed(env, msg("колодки"))
    assert any("Колодки тормозные" in t for t in s.texts())


async def test_free_text_article_search(env):
    s = await feed(env, msg("inf.11.10"))
    assert any("Фитинг" in t for t in s.texts())


async def test_free_text_goes_to_ai_when_nothing_found(env):
    *_, assistant = env
    s = await feed(env, msg("стучит что-то спереди на кочках, что посмотреть?"))
    assert assistant.asked and "колодки" in " ".join(s.texts())


async def test_product_card_and_toggles(env):
    _, _, _, repo, _ = env
    s = await feed(env, cb(ProductCb(action="open", pid=1).pack()))
    assert any(type(c).__name__ == "SendPhoto" or type(c).__name__ == "SendMessage" for c in s.calls)
    await feed(env, cb(ProductCb(action="fav", pid=1).pack()))
    assert await repo.is_favorite(42, 1)
    await feed(env, cb(ProductCb(action="sub", pid=2).pack()))
    assert await repo.is_subscribed(42, 2)
    await feed(env, cb(ProductCb(action="cart", pid=1).pack()))
    assert (await repo.cart_list(42))[0].qty == 1


async def test_catalog_navigation(env):
    s = await feed(env, msg("📦 Каталог"))
    assert s.calls
    s = await feed(env, cb(CatCb(level="models", b=0).pack()))
    s = await feed(env, cb(CatCb(level="units", b=0, m=0).pack()))
    s = await feed(env, cb(CatCb(level="items", b=0, m=0, u=0).pack()))
    assert any("Колодки" in t for t in s.texts())
    # марка без моделей сразу показывает товары
    s = await feed(env, cb(CatCb(level="models", b=1).pack()))
    assert any("Фитинг" in t for t in s.texts())


async def test_checkout_flow_sends_lead_to_managers(env, monkeypatch):
    _, _, _, repo, _ = env
    object.__setattr__(settings, "manager_chat_id", -100500)
    await repo.cart_add(42, 1, 2)
    await feed(env, cb(CartCb(action="checkout").pack()))
    await feed(env, msg("Иван"))
    await feed(env, msg("12345"))  # неверный телефон
    await feed(env, msg(contact=Contact(phone_number="89260119676", first_name="Иван")))
    await feed(env, cb(StoreCb(store="khimki").pack()))
    await feed(env, msg("-"))
    s = await feed(env, cb(LeadCb(action="confirm").pack()))
    to_managers = [c for c in s.calls if getattr(c, "chat_id", None) == -100500]
    assert to_managers and "+79260119676" in to_managers[0].text and "29087" in to_managers[0].text
    assert await repo.cart_list(42) == []
    assert (await repo.stats())["leads"] == 1


async def test_vin_flow_validates(env):
    await feed(env, msg("🔧 VIN"))
    s = await feed(env, msg("123"))
    assert s.calls  # сообщение о неверном VIN
    await feed(env, msg("WDB9340321L123456"))
    s = await feed(env, msg(keyboards.CANCEL_TEXT))
    assert s.calls


async def test_ai_mode(env):
    *_, assistant = env
    await feed(env, msg("🤖 AI-помощник"))
    s = await feed(env, msg("Какие колодки на DAF XF106?"))
    assert assistant.asked[-1][1].startswith("Какие")
    await feed(env, cb(ProductCb(action="ask", pid=1).pack()))
    assert assistant.asked[-1][2] == 1
