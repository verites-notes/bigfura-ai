import pytest

from db.models import Product
from db.repo import Repo
from db.textutil import fts_query, looks_like_article, normalize_article


@pytest.fixture
async def repo():
    r = await Repo(":memory:").connect()
    await r.upsert_products([
        Product(url="u1", name="Колодки тормозные DAF XF106", brand="TEXTAR", article="INF.11.10",
                truck_brand="DAF", model="DAF XF106", unit="Колодки DAF XF106"),
        Product(url="u2", name="Фильтр масляный MAN TGA", brand="MANN", article="W 962", in_stock=True,
                price=1500, truck_brand="MAN", model="MAN TGA", unit="Фильтры MAN TGA"),
        Product(url="u3", name="Фильтр воздушный MAN TGA", brand="MANN", article="C 30 1500",
                truck_brand="MAN", model="MAN TGA", unit="Фильтры MAN TGA"),
    ])
    yield r
    await r.close()


def test_normalize_article():
    assert normalize_article("inf.11-10 ") == "INF1110"
    assert normalize_article("С30 1500") == "C301500"  # кириллическая С
    assert looks_like_article("INF.11.10")
    assert not looks_like_article("колодки тормозные")


def test_fts_query_stems_and_synonyms():
    q = fts_query("тормозные колодки даф")
    assert '"daf"*' in q and '"тормозн"*' in q


async def test_search_article_and_text(repo):
    items, total = await repo.search("inf1110")
    assert total == 1 and items[0].brand == "TEXTAR"
    items, total = await repo.search("фильтры ман")
    assert total == 2
    assert items[0].in_stock  # в наличии выше
    items, total = await repo.search_text("фильтр", in_stock_only=True)
    assert total == 1


async def test_catalog_navigation(repo):
    assert (await repo.list_truck_brands())[0] == ("MAN", 2)
    assert await repo.list_models("MAN") == [("MAN TGA", 2)]
    assert await repo.list_units("MAN", "MAN TGA") == [("Фильтры MAN TGA", 2)]
    items, total = await repo.list_products("MAN", "MAN TGA", limit=1)
    assert total == 2 and len(items) == 1


async def test_back_in_stock_and_subscriptions(repo):
    p = (await repo.search("INF1110"))[0][0]
    assert await repo.toggle_subscription(7, p.id)
    p.in_stock = True
    assert await repo.upsert_products([p]) == [p.id]
    assert await repo.pop_subscribers(p.id) == [7]
    assert await repo.pop_subscribers(p.id) == []


async def test_cart_favorites_compare(repo):
    assert await repo.cart_add(1, 2) == 1
    assert await repo.cart_add(1, 2, 2) == 3
    await repo.cart_set_qty(1, 2, 0)
    assert await repo.cart_list(1) == []
    assert await repo.toggle_favorite(1, 1) is True
    assert [p.id for p in await repo.list_favorites(1)] == [1]
    assert await repo.toggle_favorite(1, 1) is False
    for pid in (1, 2, 3):
        await repo.toggle_compare(1, pid)
    assert len(await repo.list_compare(1)) == 3
    analogs = await repo.find_analogs(2)
    assert all(a.id != 2 for a in analogs)
