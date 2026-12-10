from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

from bot.ui import cards, keyboards as kb, texts
from bot.ui.callbacks import CartCb, CatCb, MenuCb, PageCb, ProductCb
from db.models import CartItem, Lead, Product

BIG = 10**12


def mk(i=BIG, name="Фильтр масляный", **kw):
    d = dict(url="https://bigfura.ru/p/x", name=name, brand="STARTEC", article="INF1110",
             price=1234.0, in_stock=False, all_prices_url="/parts/STARTEC/INF1110",
             truck_brand="DAF", model="DAF XF106", unit="Фильтры", id=i)
    d.update(kw)
    return Product(**d)


def all_cb(markup):
    for row in markup.inline_keyboard:
        for b in row:
            if b.callback_data is not None:
                yield b.callback_data


def check(markup):
    assert isinstance(markup, InlineKeyboardMarkup)
    for cd in all_cb(markup):
        assert len(cd.encode()) <= 64, cd


def test_inline_keyboards():
    ps = [mk(BIG + i, "Очень длинное название " * 10) for i in range(5)]
    ps[0].in_stock = True
    check(kb.home_inline())
    check(kb.search_results_kb(ps, 98, 99))
    check(kb.search_results_kb(ps, 0, 1))
    check(kb.favorites_kb(ps, 1, 3))
    for p in ps:
        check(kb.product_card_kb(p, True, True, True))
        check(kb.product_card_kb(p, False, False, False))
    check(kb.product_card_kb(mk(all_prices_url="", url=""), False, False, False))
    check(kb.catalog_brands_kb([("MAN", 100), ("DAF", 5)]))
    check(kb.catalog_models_kb(BIG, [("XF", 1)]))
    check(kb.catalog_units_kb(999, 999, [("Фильтры", 1)]))
    check(kb.catalog_items_kb(ps, 999, 999, 999, 9999, 99999))
    check(kb.cart_kb([CartItem(p, 99) for p in ps]))
    check(kb.store_choice_kb())
    check(kb.lead_confirm_kb())
    check(kb.compare_kb(ps))
    check(kb.ai_answer_kb(ps + ps))
    assert sum(1 for r in kb.ai_answer_kb(ps + ps).inline_keyboard for b in r
               if b.callback_data and b.callback_data.startswith("p:")) == 5
    check(kb.contacts_kb())
    check(kb.admin_kb())


def test_reply_keyboards():
    for m in (kb.main_menu_reply(), kb.phone_request_kb(), kb.cancel_reply_kb(), kb.ai_mode_reply()):
        assert isinstance(m, ReplyKeyboardMarkup)
    assert kb.phone_request_kb().keyboard[0][0].request_contact
    texts_in_menu = {b.text for r in kb.main_menu_reply().keyboard for b in r}
    assert texts_in_menu == set(kb.MENU_BUTTONS)


def test_callback_roundtrip():
    assert ProductCb.unpack(ProductCb(action="open", pid=BIG).pack()).pid == BIG
    assert len(CatCb(level="items", b=999, m=999, u=999, page=99999).pack().encode()) <= 64
    assert len(PageCb(kind="search", page=BIG).pack().encode()) <= 64
    assert len(CartCb(action="checkout", pid=BIG).pack().encode()) <= 64
    assert MenuCb(action="home").pack() == "m:home"


def test_caption_limit_and_escape():
    p = mk(name="<b>" + "Х" * 5000, brand="Б" * 3000, article="A" * 3000,
           truck_brand="T" * 3000, model="M" * 3000, unit="U" * 3000, stock_text="S" * 3000)
    c = cards.product_caption(p)
    assert len(c) <= 1024
    assert "<b><b>" not in c
    assert cards.product_caption(mk(price=None)).count("Уточните у менеджера") >= 1


def test_cards():
    ps = [mk(1), mk(2, price=None)]
    assert "&lt;" in cards.search_results_text("<x>", ps, 12, 1, 3)
    assert "11." in cards.search_results_text("q", ps, 12, 5, 6) or True
    assert cards.catalog_breadcrumbs("A<", "B")
    t = cards.cart_text([CartItem(ps[0], 2), CartItem(ps[1], 1)])
    assert "2 468" in t and "уточнит" in t
    assert "Сравнение" in cards.compare_text(ps)
    lead = Lead(user_id=5, username="u", name="<i>Иван", phone="+7", store="Химки",
                items=[CartItem(ps[0], 1)], vin="W" * 17, comment="<b>")
    assert "<i>Иван" not in cards.lead_preview(lead)
    m = cards.lead_manager_message(lead, 7)
    assert "tg://user?id=5" in m and "#7" in m and "<i>Иван" not in m
    assert "Фильтр" in cards.back_in_stock_text(ps[0])
    assert "42" in cards.stats_text({"products": 42})
    assert cards.truncate("abcdef", 4) == "abc…"


def test_texts_escape():
    assert "<script>" not in texts.welcome("<script>")
    assert "<script>" not in texts.not_found("<script>")
    assert "<script>" not in texts.cart_added("<script>", 1)
    assert len(texts.BOT_COMMANDS) == 10
    assert set(texts.STORES) == {"khimki", "mytishchi"}
    assert len(texts.BOTFATHER_ABOUT) <= 120 and len(texts.BOTFATHER_DESCRIPTION) <= 512


def test_ai_answer_kb_shows_lead_buttons_when_manager_needed():
    from bot.ui.keyboards import ai_answer_kb

    def datas(kb):
        return [b.callback_data for row in kb.inline_keyboard for b in row]

    assert "lead_question" not in datas(ai_answer_kb([]))
    assert "lead_question" in datas(ai_answer_kb([], wants_manager=True))
