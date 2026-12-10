"""Парсер страниц bigfura.ru (CMS Docpart): карточки товаров, sitemap, robots-правила."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from db.models import Product
from db.textutil import normalize_article

SITE_HOST = "bigfura.ru"
SITE_URL = "https://bigfura.ru"
# robots.txt: Disallow /admin/, /shop, /parts
_DISALLOWED_PREFIXES = ("/admin", "/shop", "/parts")

_BRANDS = {
    "man": "MAN", "daf": "DAF", "volvo": "Volvo", "scania": "Scania",
    "mercedes": "Mercedes-Benz", "mercedes-benz": "Mercedes-Benz", "mercedes benz": "Mercedes-Benz",
    "renault": "Renault", "iveco": "IVECO", "kamaz": "KAMAZ", "камаз": "KAMAZ",
    "sitrak": "SITRAK", "ситрак": "SITRAK", "bpw": "BPW", "saf": "SAF",
    "фитинги": "Фитинги", "масла": "Масла",
}


def normalize_truck_brand(crumb: str) -> str:
    """«Запчасти Mercedes» -> «Mercedes-Benz», «SITRAK» -> «SITRAK», «Фитинги» -> «Фитинги»."""
    s = " ".join((crumb or "").replace("\xa0", " ").split())
    s = re.sub(r"^запчасти(\s+для)?\s+", "", s, flags=re.I).strip()
    low = s.lower()
    if low in _BRANDS:
        return _BRANDS[low]
    if "shacman" in low or "шакман" in low or "shaanxi" in low:
        return "Shacman"
    for key, val in _BRANDS.items():
        if re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", low):
            return val
    return s


def _normalize_model(crumb: str, truck_brand: str) -> str:
    s = " ".join((crumb or "").replace("\xa0", " ").split())
    s = re.sub(r"^запчасти(\s+для)?\s+", "", s, flags=re.I).strip()
    if not s:
        return ""
    if truck_brand and truck_brand.lower() not in s.lower():
        s = f"{truck_brand} {s}"
    return s


def parse_price(text: str | None) -> float | None:
    """«₽ 11 040», «1 234,50 ₽», «1234 руб.» -> float; «Уточните у менеджера» -> None."""
    if not text:
        return None
    s = text.replace("\xa0", " ").replace(" ", " ").replace("&nbsp;", " ")
    m = re.search(r"\d[\d\s]*(?:[.,]\d{1,2})?", s)
    if not m:
        return None
    num = re.sub(r"\s+", "", m.group(0)).replace(",", ".")
    try:
        val = float(num)
    except ValueError:
        return None
    return val if val > 0 else None


def _txt(node) -> str:
    return " ".join(node.text(separator=" ", strip=True).replace("\xa0", " ").split()) if node else ""


def _crumbs(tree: LexborHTMLParser, h1: str) -> list[str]:
    names: list[str] = []
    for li in tree.css('[itemprop="itemListElement"]'):
        a = li.css_first("a")
        if a is None:  # последний элемент (сам товар) — без ссылки
            continue
        href = (a.attributes.get("href") or "").rstrip("/")
        if href in ("", SITE_URL, "http://bigfura.ru"):  # «Главная»
            continue
        name_node = li.css_first('[itemprop="name"]') or a
        name = _txt(name_node)
        if name and name != h1:
            names.append(name)
    return names


def _abs(url: str) -> str:
    return urljoin(SITE_URL + "/", url) if url else ""


def parse_product(html: str, url: str) -> Product | None:
    """Разбирает карточку товара. None — если на странице нет div.product_page."""
    tree = LexborHTMLParser(html)
    page = tree.css_first("div.product_page")
    if page is None:
        return None
    h1 = _txt(tree.css_first("h1"))
    if not h1:
        return None

    # Основной блок справа; ниже на странице есть плитки похожих товаров с теми же классами.
    main = page.css_first("div.div_product_price") or page
    brand = _txt(main.css_first(".product_div_manufacturer"))
    article = _txt(main.css_first(".product_div_article"))

    price_text = _txt(main.css_first(".price_div_text"))
    price = parse_price(price_text)

    stock_text = _txt(main.css_first(".product_div_exist_info"))
    sug = page.css_first(".product_suggestions_box")
    if sug is not None:
        # Блок «Предложения по товару»: запасной источник цены/наличия.
        for row in sug.css(".product_suggestions"):
            if "product_suggestions_header" in (row.attributes.get("class") or ""):
                continue
            if price is None:
                p = parse_price(_txt(row.css_first(".price")))
                if p is not None:
                    price = p
                    price_text = price_text or _txt(row.css_first(".price"))
            if not stock_text:
                stock_text = _txt(row.css_first(".exist_details"))
            break
    low = stock_text.lower()
    in_stock = "наличи" in low and "под заказ" not in low

    img = main.parent.css_first(".div_product_img_big img") if main.parent else None
    img = img or page.css_first(".div_product_img_big img")
    image_url = _abs(img.attributes.get("src") or "") if img else ""

    btn = page.css_first(".product_div_article_button a")
    all_prices_url = (btn.attributes.get("href") or "").strip() if btn else ""
    if all_prices_url.startswith("http"):
        all_prices_url = urlsplit(all_prices_url).path

    path = _crumbs(tree, h1)
    truck_brand = normalize_truck_brand(path[0]) if path else ""
    model = _normalize_model(path[1], truck_brand) if len(path) >= 3 else ""
    unit = path[-1] if len(path) >= 2 else ""

    return Product(
        url=url.split("#")[0],
        name=h1,
        brand=brand,
        article=article,
        article_norm=normalize_article(article),
        price=price,
        price_text=price_text,
        in_stock=in_stock,
        stock_text=stock_text,
        image_url=image_url,
        truck_brand=truck_brand,
        model=model,
        unit=unit,
        category_path=path,
        all_prices_url=all_prices_url,
    )


def parse_sitemap(xml: str) -> tuple[list[str], list[str]]:
    """Возвращает (urls страниц, urls вложенных sitemap)."""
    pages: list[str] = []
    nested: list[str] = []
    for block in re.finditer(r"<(url|sitemap)\b[^>]*>(.*?)</\1>", xml, flags=re.S | re.I):
        m = re.search(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", block.group(2), flags=re.S)
        if not m:
            continue
        loc = m.group(1).replace("&amp;", "&")
        (nested if block.group(1).lower() == "sitemap" else pages).append(loc)
    return pages, nested


def is_allowed(url: str) -> bool:
    """Только bigfura.ru и только то, что не закрыто в robots.txt (/admin/, /shop, /parts)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ("http", "https"):
        return False
    host = (parts.hostname or "").lower()
    if host not in (SITE_HOST, "www." + SITE_HOST):
        return False
    path = parts.path or "/"
    low = path.lower()
    return not any(low.startswith(p) for p in _DISALLOWED_PREFIXES)
