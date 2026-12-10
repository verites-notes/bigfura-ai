"""Форматирование сообщений (Telegram HTML). Чистые функции."""
from __future__ import annotations

from html import escape

from db.models import CartItem, Lead, Product

SITE = "https://bigfura.ru"
KIND_TITLES = {"order": "🛒 Заказ", "vin": "🔧 Подбор по VIN", "question": "❓ Вопрос"}


def truncate(s: str, n: int) -> str:
    s = (s or "").strip()
    if len(s) <= n:
        return s
    return s[: max(n - 1, 0)].rstrip() + "…"


def _e(s: str, n: int | None = None) -> str:
    s = s or ""
    return escape(truncate(s, n) if n else s)


def _stock(p: Product) -> str:
    return "🟢 В наличии" if p.in_stock else "🟠 Под заказ"


def _price(p: Product) -> str:
    return escape(p.price_display)


def product_caption(p: Product) -> str:
    lines = [f"<b>{_e(p.name, 220)}</b>", ""]
    if p.brand:
        lines.append(f"🏭 Бренд: {_e(p.brand, 60)}")
    if p.article:
        lines.append(f"🏷 Артикул: <code>{_e(p.article, 60)}</code>")
    lines.append(f"💰 Цена: <b>{_price(p)}</b>")
    stock = _stock(p)
    if p.stock_text:
        stock += f" · {_e(p.stock_text, 60)}"
    lines.append(stock)
    apply = [x for x in (p.truck_brand, p.model, p.unit) if x]
    if apply:
        lines.append("")
        lines.append("🚛 Применимость: " + " › ".join(_e(x, 70) for x in apply))
    lines.append("")
    lines.append("📍 Химки · Мытищи")
    lines.append("<i>Цену и наличие уточнит менеджер.</i>" if p.price is None else "<i>Добавьте в корзину — менеджер подтвердит заказ.</i>")
    text = "\n".join(lines)
    return text if len(text) <= 1024 else text[:1020]  # запас; поля уже ограничены


def product_short(p: Product, i: int) -> str:
    icon = "🟢" if p.in_stock else "🟠"
    art = f" · <code>{_e(p.article, 30)}</code>" if p.article else ""
    return f"{i}. {icon} <b>{_e(p.name, 70)}</b>{art}\n    💰 {_price(p)}"


def search_results_text(
    query: str, products: list[Product], total: int, page: int, pages: int, page_size: int = 8
) -> str:
    head = f"🔍 <b>«{_e(query, 80)}»</b> — найдено: {total}" if query else f"Товаров: {total}"
    if pages > 1:
        head += f" · стр. {page + 1}/{pages}"
    start = page * page_size  # сквозная нумерация между страницами
    body = "\n\n".join(product_short(p, start + k + 1) for k, p in enumerate(products))
    return f"{head}\n\n{body}\n\n<i>🟢 в наличии · 🟠 под заказ. Нажмите на товар ниже.</i>"


def catalog_breadcrumbs(*parts: str) -> str:
    parts = tuple(x for x in parts if x)
    crumbs = " › ".join(f"<b>{escape(x)}</b>" if k == len(parts) - 1 else escape(x) for k, x in enumerate(parts))
    return f"📦 {crumbs}" if crumbs else "📦 <b>Каталог</b>"


def _line_sum(it: CartItem) -> float | None:
    return None if it.product.price is None else it.product.price * it.qty


def _money(v: float) -> str:
    return f"{v:,.0f} ₽".replace(",", " ")


def cart_text(items: list[CartItem]) -> str:
    lines = ["🛒 <b>Корзина</b>", ""]
    total, unknown = 0.0, 0
    for k, it in enumerate(items, 1):
        s = _line_sum(it)
        if s is None:
            unknown += 1
            price = "цена по запросу"
        else:
            total += s
            price = f"{_money(it.product.price)} × {it.qty} = <b>{_money(s)}</b>"
        art = f" · <code>{_e(it.product.article, 30)}</code>" if it.product.article else ""
        lines.append(f"{k}. {_e(it.product.name, 70)}{art}\n    {it.qty} шт. · {price}")
    lines.append("")
    if total:
        lines.append(f"💰 Итого по известным ценам: <b>{_money(total)}</b>")
    if unknown:
        lines.append(f"ℹ️ Цены {unknown} поз. уточнит менеджер.")
    lines.append("<i>Нажмите «Оформить заявку» — менеджер свяжется с вами.</i>")
    return "\n".join(lines)


def compare_text(products: list[Product]) -> str:
    lines = ["⚖️ <b>Сравнение</b>"]
    for k, p in enumerate(products, 1):
        lines.append("")
        lines.append(f"<b>{k}. {_e(p.name, 80)}</b>")
        lines.append(f"🏭 {_e(p.brand, 40) or '—'} · 🏷 <code>{_e(p.article, 40) or '—'}</code>")
        lines.append(f"💰 {_price(p)} · {_stock(p)}")
        apply = " › ".join(_e(x, 50) for x in (p.truck_brand, p.model, p.unit) if x)
        if apply:
            lines.append(f"🚛 {apply}")
    priced = [p for p in products if p.price is not None]
    if len(priced) >= 2:
        best = min(priced, key=lambda x: x.price)
        lines.append("")
        lines.append(f"💡 Самая низкая цена: <b>{_e(best.name, 50)}</b> — {_price(best)}")
    return "\n".join(lines)


def lead_preview(lead: Lead) -> str:
    lines = [f"📝 <b>Проверьте заявку</b>", ""]
    lines.append(f"Тип: {KIND_TITLES.get(lead.kind, lead.kind)}")
    lines.append(f"👤 Имя: {_e(lead.name, 80)}")
    lines.append(f"📞 Телефон: <code>{_e(lead.phone, 30)}</code>")
    lines.append(f"📍 Магазин: {_e(lead.store, 40)}")
    if lead.vin:
        lines.append(f"🔧 VIN: <code>{_e(lead.vin, 20)}</code>")
    if lead.comment:
        lines.append(f"💬 Комментарий: {_e(lead.comment, 400)}")
    if lead.items:
        lines.append("")
        lines.append("<b>Позиции:</b>")
        for k, it in enumerate(lead.items[:20], 1):
            lines.append(f"{k}. {_e(it.product.name, 60)} × {it.qty}")
    lines.append("")
    lines.append("<i>Всё верно? Подтвердите отправку.</i>")
    return "\n".join(lines)


def lead_manager_message(lead: Lead, lead_id: int) -> str:
    title = KIND_TITLES.get(lead.kind, lead.kind)
    lines = [f"🆕 <b>Заявка #{lead_id}</b> · {title}", ""]
    who = f"👤 <a href=\"tg://user?id={int(lead.user_id)}\">{_e(lead.name, 80)}</a>"
    if lead.username:
        who += f" · @{escape(lead.username.lstrip('@'))}"
    lines.append(who)
    lines.append(f"📞 <code>{_e(lead.phone, 30)}</code>")
    lines.append(f"📍 {_e(lead.store, 40)}")
    if lead.vin:
        lines.append(f"🔧 VIN: <code>{_e(lead.vin, 20)}</code>")
    if lead.comment:
        lines.append(f"💬 {_e(lead.comment, 500)}")
    if lead.items:
        lines.append("")
        lines.append("<b>Позиции:</b>")
        total, unknown = 0.0, 0
        for k, it in enumerate(lead.items[:30], 1):
            p = it.product
            name = _e(p.name, 70)
            link = f"<a href=\"{escape(p.url, quote=True)}\">{name}</a>" if p.url else name
            art = f" · <code>{_e(p.article, 30)}</code>" if p.article else ""
            s = _line_sum(it)
            if s is None:
                unknown += 1
                price = "цена по запросу"
            else:
                total += s
                price = f"{_money(p.price)} × {it.qty} = {_money(s)}"
            lines.append(f"{k}. {link}{art}\n    {it.qty} шт. · {price}")
        if len(lead.items) > 30:
            lines.append(f"… и ещё {len(lead.items) - 30} поз.")
        lines.append("")
        if total:
            lines.append(f"💰 Итого (известные цены): <b>{_money(total)}</b>")
        if unknown:
            lines.append(f"ℹ️ Без цены: {unknown} поз.")
    return "\n".join(lines)[:4000]


def back_in_stock_text(p: Product) -> str:
    return (
        "🔔 <b>Товар появился в наличии!</b>\n\n"
        f"<b>{_e(p.name, 200)}</b>\n"
        + (f"🏷 <code>{_e(p.article, 40)}</code>\n" if p.article else "")
        + f"💰 {_price(p)}\n\n<i>Откройте карточку, чтобы добавить в корзину.</i>"
    )


def stats_text(stats: dict) -> str:
    g = lambda k: stats.get(k, "—")  # noqa: E731
    return (
        "📊 <b>Статистика</b>\n\n"
        f"📦 Товаров: <b>{g('products')}</b> (в наличии: {g('in_stock')})\n"
        f"👥 Пользователей: <b>{g('users')}</b> (за 24 ч: {g('active_24h')})\n"
        f"📝 Заявок: <b>{g('leads')}</b> (за 24 ч: {g('leads_24h')})\n"
        f"🔔 Подписок: <b>{g('subscriptions')}</b>\n"
        f"🕘 Последний обход: {escape(str(g('last_crawl')))}"
    )
