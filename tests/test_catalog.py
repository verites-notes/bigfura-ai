from pathlib import Path

import httpx
import pytest

from catalog.crawler import crawl
from catalog.parser import (
    is_allowed,
    normalize_truck_brand,
    parse_price,
    parse_product,
    parse_sitemap,
)
from db.repo import Repo

FX = Path(__file__).parent / "fixtures"


def fx(name: str) -> str:
    return (FX / name).read_text(encoding="utf-8")


def test_parse_fiting_on_order():
    url = "https://bigfura.ru/fitingi/fiting-pryamoj-10x1-inf-11-10-startec"
    p = parse_product(fx("product_fiting.html"), url)
    assert p is not None
    assert p.name == "Фитинг прямой 10x1 INF.11.10 STARTEC"
    assert p.brand == "STARTEC"
    assert p.article == "INF1110"
    assert p.article_norm == "INF1110"
    assert p.price is None
    assert "Уточните" in p.price_text
    assert p.in_stock is False
    assert p.stock_text == "Под заказ"
    assert p.image_url == "https://bigfura.ru/content/shop/catalogue/watermark.php?image_id=2064"
    assert p.all_prices_url == "/parts/STARTEC/INF1110"
    assert p.truck_brand == "Фитинги"
    assert p.model == ""
    assert p.unit == ""
    assert p.category_path == ["Фитинги"]
    assert p.url == url


def test_parse_daf_in_stock_with_price():
    p = parse_product(fx("product_daf_instock.html"), "https://bigfura.ru/x")
    assert p is not None
    assert p.name == "Насос подъема кабины DAF 974991 EMMERRE"
    assert p.brand == "EMMERRE"
    assert p.article == "974991"
    assert p.price == 11040.0
    assert p.in_stock is True
    assert p.stock_text.startswith("В наличии")
    assert p.truck_brand == "DAF"
    assert p.model == "DAF XF95"
    assert p.unit == "Запчасти подвески DAF XF95"
    assert p.category_path == ["Запчасти DAF", "Запчасти DAF XF95", "Запчасти подвески DAF XF95"]


def test_parse_sitrak():
    p = parse_product(fx("product_sitrak.html"), "https://bigfura.ru/y")
    assert p is not None
    assert p.brand == "SITRAK"
    assert p.article == "812W416100021TW0001"
    assert p.truck_brand == "SITRAK"
    assert p.model == "SITRAK C7H самосвал"
    assert p.unit == "Бампер и кузовные запчасти SITRAK C7H"
    assert p.in_stock is False


def test_parse_bpw_two_level_path():
    p = parse_product(fx("product_bpw.html"), "https://bigfura.ru/z")
    assert p is not None
    assert p.truck_brand == "BPW"
    assert p.model == ""
    assert p.unit == "Запчасти подвески BPW"
    assert p.brand == "SAMPA"


def test_category_page_is_not_product():
    assert parse_product(fx("category_daf_xf106.html"), "https://bigfura.ru/zapchasti-daf") is None
    assert parse_product("<html><body>hi</body></html>", "https://bigfura.ru/") is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("1 234,50 ₽", 1234.5),
        ("1234 руб.", 1234.0),
        ("1\xa0234\xa0₽", 1234.0),
        ("₽ 11 040", 11040.0),
        ("455", 455.0),
        ("Уточните у менеджера", None),
        ("", None),
        (None, None),
        ("0 ₽", None),
    ],
)
def test_parse_price(text, expected):
    assert parse_price(text) == expected


def test_parse_sitemap():
    idx = """<?xml version="1.0"?><sitemapindex xmlns="x">
    <sitemap><loc>https://bigfura.ru/sitemap1.xml</loc></sitemap>
    <sitemap><loc>https://bigfura.ru/sitemap-pages.xml</loc></sitemap></sitemapindex>"""
    assert parse_sitemap(idx) == ([], ["https://bigfura.ru/sitemap1.xml", "https://bigfura.ru/sitemap-pages.xml"])
    urls = """<urlset><url><loc>https://bigfura.ru/a</loc><priority>1</priority></url>
    <url><loc>https://bigfura.ru/b?x=1&amp;y=2</loc></url></urlset>"""
    assert parse_sitemap(urls) == (["https://bigfura.ru/a", "https://bigfura.ru/b?x=1&y=2"], [])


@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://bigfura.ru/fitingi/x", True),
        ("https://bigfura.ru/", True),
        ("https://bigfura.ru/parts/STARTEC/INF1110", False),
        ("https://bigfura.ru/shop/catalog", False),
        ("https://bigfura.ru/shop", False),
        ("https://bigfura.ru/admin/", False),
        ("https://evil.com/fitingi", False),
        ("https://bigfura.ru.evil.com/x", False),
        ("ftp://bigfura.ru/x", False),
    ],
)
def test_is_allowed(url, ok):
    assert is_allowed(url) is ok


@pytest.mark.parametrize(
    "crumb,expected",
    [
        ("Запчасти DAF", "DAF"),
        ("Запчасти Mercedes", "Mercedes-Benz"),
        ("Запчасти Volvo", "Volvo"),
        ("SITRAK", "SITRAK"),
        ("Запчасти для SITRAK C7H", "SITRAK"),
        ("Запчасти IVECO", "IVECO"),
        ("Запчасти KAMAZ", "KAMAZ"),
        ("Shaanxi Shacman", "Shacman"),
        ("BPW", "BPW"),
        ("Фитинги", "Фитинги"),
        ("Неизвестное", "Неизвестное"),
    ],
)
def test_normalize_truck_brand(crumb, expected):
    assert normalize_truck_brand(crumb) == expected


# ---------- crawl с подменённым HTTP ----------
@pytest.mark.asyncio
async def test_crawl_with_mock_transport(monkeypatch):
    monkeypatch.setattr("catalog.crawler.BACKOFF_BASE_S", 0.01)
    base = "https://bigfura.ru"
    fiting = fx("product_fiting.html")
    daf = fx("product_daf_instock.html")
    cat = fx("category_daf_xf106.html")
    requested: list[str] = []
    pages = {
        "/sitemap.xml": f'<sitemapindex><sitemap><loc>{base}/sitemap1.xml</loc></sitemap></sitemapindex>',
        "/sitemap1.xml": (
            "<urlset>"
            f"<url><loc>{base}/zapchasti-daf</loc></url>"
            f"<url><loc>{base}/fitingi/f1</loc></url>"
            f"<url><loc>{base}/zapchasti-daf/p1</loc></url>"
            f"<url><loc>{base}/parts/X/Y</loc></url>"
            f"<url><loc>{base}/shop/z</loc></url>"
            f"<url><loc>{base}/flaky</loc></url>"
            "</urlset>"
        ),
        "/zapchasti-daf": cat,
        "/fitingi/f1": fiting,
        "/zapchasti-daf/p1": daf,
    }
    flaky = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        requested.append(req.url.path)
        assert req.headers["user-agent"].startswith("BigfuraBot/1.0")
        if req.url.path == "/flaky":
            flaky["n"] += 1
            return httpx.Response(503 if flaky["n"] < 2 else 200, text=fiting.replace("INF1110", "INF9999"))
        if req.url.path in pages:
            return httpx.Response(200, text=pages[req.url.path])
        return httpx.Response(404)

    repo = await Repo(":memory:").connect()
    progress: list[tuple[int, int]] = []

    async def on_progress(d, t):
        progress.append((d, t))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await crawl(repo, rps=0, concurrency=2, on_progress=on_progress, client=client)

    assert not any(p.startswith(("/parts", "/shop")) for p in requested)
    assert res.urls_total == 4
    assert res.products_saved == 3
    assert res.errors == 0
    assert progress[-1] == (4, 4)
    assert await repo.count_products() == 3
    assert await repo.get_meta("last_crawl")
    await repo.close()


@pytest.mark.asyncio
async def test_crawl_limit_and_back_in_stock():
    base = "https://bigfura.ru"
    instock = fx("product_daf_instock.html")
    order = instock.replace("В наличии", "Под заказ")
    state = {"html": order}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/sitemap.xml":
            return httpx.Response(200, text=f"<urlset><url><loc>{base}/a</loc></url><url><loc>{base}/b</loc></url></urlset>")
        if req.url.path == "/a":
            return httpx.Response(200, text=state["html"])
        return httpx.Response(500)

    repo = await Repo(":memory:").connect()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        r1 = await crawl(repo, limit=1, rps=0, client=client)
        assert (r1.urls_total, r1.products_saved, r1.back_in_stock) == (1, 1, [])
        state["html"] = instock
        r2 = await crawl(repo, limit=1, rps=0, client=client)
        assert len(r2.back_in_stock) == 1
    await repo.close()
