"""Клавиатуры бота."""
from __future__ import annotations

from urllib.parse import quote

from aiogram.types import (
    InlineKeyboardButton as IB,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from bot.ui.callbacks import (
    NOOP, AI_RESET, LEAD_QUESTION,
    AdminCb, CartCb, CatCb, CompareCb, LeadCb, MenuCb, PageCb, ProductCb, StoreCb,
)
from db.models import CartItem, Product

SITE = "https://bigfura.ru"
CANCEL_TEXT = "❌ Отмена"
AI_RESET_TEXT = "🔄 Новый диалог"
AI_EXIT_TEXT = "🏠 Главное меню"

MENU_BUTTONS: dict[str, str] = {
    "🔍 Поиск": "search",
    "📦 Каталог": "catalog",
    "🤖 AI-помощник": "ai",
    "🔧 VIN": "vin",
    "🛒 Корзина": "cart",
    "⭐ Избранное": "fav",
    "⚖️ Сравнение": "compare",
    "📍 Контакты": "contacts",
    "❓ Помощь": "help",
}

_MENU_ROWS = [
    ["🔍 Поиск", "📦 Каталог"],
    ["🤖 AI-помощник", "🔧 VIN"],
    ["🛒 Корзина", "⭐ Избранное", "⚖️ Сравнение"],
    ["📍 Контакты", "❓ Помощь"],
]

YANDEX_MAPS = "https://yandex.ru/maps/?text="
KHIMKI_ADDR = "Ленинградское шоссе, мкр Подрезково, квартал Кирилловка, вл. 2, стр. 1, Химки"
MYTISHCHI_ADDR = "Ярославское шоссе, Мытищи"


def _short(s: str, n: int) -> str:
    s = (s or "").strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _menu_btn() -> IB:
    return IB(text="🏠 Меню", callback_data=MenuCb(action="home").pack())


def main_menu_reply() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=t) for t in row] for row in _MENU_ROWS],
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="Артикул или название детали…",
    )


def home_inline() -> InlineKeyboardMarkup:
    def b(text: str, a: str) -> IB:
        return IB(text=text, callback_data=MenuCb(action=a).pack())
    return InlineKeyboardMarkup(inline_keyboard=[
        [b("🔍 Поиск", "search"), b("📦 Каталог", "catalog")],
        [b("🤖 AI-помощник", "ai"), b("🔧 Подбор по VIN", "vin")],
        [b("🛒 Корзина", "cart"), b("⭐ Избранное", "fav")],
        [b("⚖️ Сравнение", "compare"), b("📍 Контакты", "contacts")],
    ])


def _pager(kind_cb, page: int, pages: int) -> list[IB]:
    """kind_cb(page) -> packed callback_data."""
    return [
        IB(text="◀️", callback_data=kind_cb(max(page - 1, 0)) if page > 0 else NOOP),
        IB(text=f"{page + 1}/{pages}", callback_data=NOOP),
        IB(text="▶️", callback_data=kind_cb(page + 1) if page < pages - 1 else NOOP),
    ]


def _product_rows(products: list[Product]) -> list[list[IB]]:
    return [[IB(
        text=f"{'🟢' if p.in_stock else '🟠'} {_short(p.name, 40)}",
        callback_data=ProductCb(action="open", pid=p.id or 0).pack(),
    )] for p in products]


def search_results_kb(products: list[Product], page: int, pages: int, kind: str = "search") -> InlineKeyboardMarkup:
    rows = _product_rows(products)
    if pages > 1:
        rows.append(_pager(lambda pg: PageCb(kind=kind, page=pg).pack(), page, pages))
    rows.append([_menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def favorites_kb(products: list[Product], page: int, pages: int) -> InlineKeyboardMarkup:
    return search_results_kb(products, page, pages, kind="fav")


def product_card_kb(p: Product, is_fav: bool, in_compare: bool, is_sub: bool) -> InlineKeyboardMarkup:
    pid = p.id or 0

    def pb(text: str, a: str) -> IB:
        return IB(text=text, callback_data=ProductCb(action=a, pid=pid).pack())

    rows = [
        [pb("🛒 В корзину", "cart")],
        [pb("⭐ В избранном" if is_fav else "☆ В избранное", "fav"),
         pb("⚖️ В сравнении" if in_compare else "⚖️ Сравнить", "cmp")],
        [pb("🔁 Аналоги", "analogs"), pb("🤖 Спросить AI", "ask")],
    ]
    if not p.in_stock:
        rows.append([pb("🔕 Не уведомлять" if is_sub else "🔔 Сообщить о поступлении", "sub")])
    links: list[IB] = []
    if p.url:
        links.append(IB(text="🌐 На сайте", url=p.url))
    if p.all_prices_url:
        href = p.all_prices_url if p.all_prices_url.startswith("http") else SITE + p.all_prices_url
        links.append(IB(text="💰 Все цены", url=href))
    if links:
        rows.append(links)
    rows.append([IB(text="📍 Контакты", callback_data=MenuCb(action="contacts").pack()), _menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _grid(buttons: list[IB], cols: int) -> list[list[IB]]:
    return [buttons[i:i + cols] for i in range(0, len(buttons), cols)]


def catalog_brands_kb(brands: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    btns = [IB(text=_short(f"{n} · {c}", 22), callback_data=CatCb(level="models", b=i).pack())
            for i, (n, c) in enumerate(brands)]
    rows = _grid(btns, 2)
    rows.append([_menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_models_kb(b: int, models: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    btns = [IB(text=_short(f"{n} · {c}", 24), callback_data=CatCb(level="units", b=b, m=i).pack())
            for i, (n, c) in enumerate(models)]
    rows = _grid(btns, 2)
    rows.append([IB(text="◀️ Марки", callback_data=CatCb(level="brands").pack()), _menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_units_kb(b: int, m: int, units: list[tuple[str, int]]) -> InlineKeyboardMarkup:
    rows = [[IB(text=_short(f"{n} · {c}", 40),
                callback_data=CatCb(level="items", b=b, m=m, u=i).pack())]
            for i, (n, c) in enumerate(units)]
    rows.append([IB(text="◀️ Модели", callback_data=CatCb(level="models", b=b).pack()), _menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def catalog_items_kb(products: list[Product], b: int, m: int, u: int, page: int, pages: int) -> InlineKeyboardMarkup:
    rows = _product_rows(products)
    if pages > 1:
        rows.append(_pager(lambda pg: CatCb(level="items", b=b, m=m, u=u, page=pg).pack(), page, pages))
    if u >= 0:
        back = IB(text="◀️ Узлы", callback_data=CatCb(level="units", b=b, m=m).pack())
    elif m >= 0:
        back = IB(text="◀️ Модели", callback_data=CatCb(level="models", b=b).pack())
    else:
        back = IB(text="◀️ Марки", callback_data=CatCb(level="brands").pack())
    rows.append([back, _menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def cart_kb(items: list[CartItem]) -> InlineKeyboardMarkup:
    rows: list[list[IB]] = []
    for it in items:
        pid = it.product.id or 0
        rows.append([
            IB(text="➖", callback_data=CartCb(action="dec", pid=pid).pack()),
            IB(text=f"{_short(it.product.name, 18)} ×{it.qty}",
               callback_data=ProductCb(action="open", pid=pid).pack()),
            IB(text="➕", callback_data=CartCb(action="inc", pid=pid).pack()),
            IB(text="🗑", callback_data=CartCb(action="del", pid=pid).pack()),
        ])
    rows.append([IB(text="🧹 Очистить", callback_data=CartCb(action="clear").pack()),
                 IB(text="🔍 Ещё товар", callback_data=MenuCb(action="search").pack())])
    rows.append([IB(text="✅ Оформить заявку", callback_data=CartCb(action="checkout").pack())])
    rows.append([_menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def store_choice_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [IB(text="📍 Химки", callback_data=StoreCb(store="khimki").pack()),
         IB(text="📍 Мытищи", callback_data=StoreCb(store="mytishchi").pack())],
    ])


def phone_request_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📞 Отправить номер", request_contact=True)],
                  [KeyboardButton(text=CANCEL_TEXT)]],
        resize_keyboard=True, one_time_keyboard=True,
        input_field_placeholder="+7 900 000 00 00",
    )


def cancel_reply_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=CANCEL_TEXT)]],
        resize_keyboard=True,
    )


def lead_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [IB(text="✅ Отправить", callback_data=LeadCb(action="confirm").pack())],
        [IB(text="✏️ Изменить", callback_data=LeadCb(action="edit").pack()),
         IB(text="❌ Отмена", callback_data=LeadCb(action="cancel").pack())],
    ])


def compare_kb(products: list[Product]) -> InlineKeyboardMarkup:
    rows = [[IB(text=f"{k}. {_short(p.name, 36)}",
                callback_data=ProductCb(action="open", pid=p.id or 0).pack())]
            for k, p in enumerate(products, 1)]
    rows.append([IB(text="🧹 Очистить сравнение", callback_data=CompareCb(action="clear").pack())])
    rows.append([_menu_btn()])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ai_answer_kb(products: list[Product], wants_manager: bool = False) -> InlineKeyboardMarkup:
    rows = _product_rows(products[:5])
    if wants_manager:
        rows.append([IB(text="📝 Оставить заявку", callback_data=LEAD_QUESTION),
                     IB(text="🔧 Подбор по VIN", callback_data=MenuCb(action="vin").pack())])
    rows.append([IB(text="🧑‍💼 Связаться с менеджером", callback_data=MenuCb(action="contacts").pack())])
    rows.append([IB(text="🔄 Новый диалог", callback_data=AI_RESET)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ai_mode_reply() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=AI_RESET_TEXT), KeyboardButton(text=AI_EXIT_TEXT)]],
        resize_keyboard=True, is_persistent=True,
        input_field_placeholder="Задайте вопрос по запчастям…",
    )


def contacts_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [IB(text="🌐 Сайт", url=SITE), IB(text="📍 Контакты", url=f"{SITE}/kontakty")],
        [IB(text="🚚 Доставка", url=f"{SITE}/o-dostavke"), IB(text="💳 Оплата", url=f"{SITE}/ob-oplate")],
        [IB(text="🗺 Химки", url=YANDEX_MAPS + quote(KHIMKI_ADDR)),
         IB(text="🗺 Мытищи", url=YANDEX_MAPS + quote(MYTISHCHI_ADDR))],
        [IB(text="📝 Оставить заявку", callback_data=LEAD_QUESTION)],
        [_menu_btn()],
    ])


def admin_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [IB(text="📊 Статистика", callback_data=AdminCb(action="stats").pack()),
         IB(text="🔄 Переобход", callback_data=AdminCb(action="crawl").pack())],
    ])
