"""Асинхронный репозиторий на SQLite + FTS5. Единая точка доступа к данным для бота, AI и краулера."""
from __future__ import annotations

import json
import os
import time
from typing import Iterable

import aiosqlite

from db.models import CartItem, Product
from db.textutil import fts_query, fts_query_any, normalize_article

SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    url TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    brand TEXT DEFAULT '',
    article TEXT DEFAULT '',
    article_norm TEXT DEFAULT '',
    price REAL,
    price_text TEXT DEFAULT '',
    in_stock INTEGER DEFAULT 0,
    stock_text TEXT DEFAULT '',
    image_url TEXT DEFAULT '',
    truck_brand TEXT DEFAULT '',
    model TEXT DEFAULT '',
    unit TEXT DEFAULT '',
    category_path TEXT DEFAULT '[]',
    all_prices_url TEXT DEFAULT '',
    updated_at INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_products_article ON products(article_norm);
CREATE INDEX IF NOT EXISTS ix_products_cat ON products(truck_brand, model, unit);

CREATE VIRTUAL TABLE IF NOT EXISTS products_fts USING fts5(
    name, brand, article, truck_brand, model, unit,
    content='products', content_rowid='id', tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS products_ai AFTER INSERT ON products BEGIN
  INSERT INTO products_fts(rowid, name, brand, article, truck_brand, model, unit)
  VALUES (new.id, new.name, new.brand, new.article || ' ' || new.article_norm, new.truck_brand, new.model, new.unit);
END;
CREATE TRIGGER IF NOT EXISTS products_ad AFTER DELETE ON products BEGIN
  INSERT INTO products_fts(products_fts, rowid, name, brand, article, truck_brand, model, unit)
  VALUES ('delete', old.id, old.name, old.brand, old.article || ' ' || old.article_norm, old.truck_brand, old.model, old.unit);
END;
CREATE TRIGGER IF NOT EXISTS products_au AFTER UPDATE ON products BEGIN
  INSERT INTO products_fts(products_fts, rowid, name, brand, article, truck_brand, model, unit)
  VALUES ('delete', old.id, old.name, old.brand, old.article || ' ' || old.article_norm, old.truck_brand, old.model, old.unit);
  INSERT INTO products_fts(rowid, name, brand, article, truck_brand, model, unit)
  VALUES (new.id, new.name, new.brand, new.article || ' ' || new.article_norm, new.truck_brand, new.model, new.unit);
END;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
    created_at INTEGER, last_seen INTEGER
);
CREATE TABLE IF NOT EXISTS favorites (
    user_id INTEGER, product_id INTEGER, created_at INTEGER,
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS cart (
    user_id INTEGER, product_id INTEGER, qty INTEGER DEFAULT 1,
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS compare (
    user_id INTEGER, product_id INTEGER, created_at INTEGER,
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS subscriptions (
    user_id INTEGER, product_id INTEGER, created_at INTEGER,
    PRIMARY KEY (user_id, product_id)
);
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT,
    payload TEXT, created_at INTEGER
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_COLS = (
    "id, url, name, brand, article, article_norm, price, price_text, in_stock, stock_text, "
    "image_url, truck_brand, model, unit, category_path, all_prices_url"
)
COMPARE_LIMIT = 4


def _row_to_product(r: aiosqlite.Row | tuple) -> Product:
    return Product(
        id=r[0], url=r[1], name=r[2], brand=r[3], article=r[4], article_norm=r[5],
        price=r[6], price_text=r[7], in_stock=bool(r[8]), stock_text=r[9], image_url=r[10],
        truck_brand=r[11], model=r[12], unit=r[13], category_path=json.loads(r[14] or "[]"),
        all_prices_url=r[15],
    )


class Repo:
    def __init__(self, path: str):
        self.path = path
        self.db: aiosqlite.Connection | None = None

    # ---------- lifecycle ----------
    async def connect(self) -> "Repo":
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.db = await aiosqlite.connect(self.path)
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.executescript(SCHEMA)
        await self.db.commit()
        return self

    async def close(self) -> None:
        if self.db:
            await self.db.close()

    async def _all(self, sql: str, args: Iterable = ()) -> list[tuple]:
        async with self.db.execute(sql, tuple(args)) as cur:
            return list(await cur.fetchall())

    async def _one(self, sql: str, args: Iterable = ()) -> tuple | None:
        async with self.db.execute(sql, tuple(args)) as cur:
            return await cur.fetchone()

    # ---------- products ----------
    async def upsert_products(self, products: list[Product]) -> list[int]:
        """Сохраняет товары. Возвращает id товаров, которые перешли из «Под заказ» в «В наличии»."""
        back_in_stock: list[int] = []
        now = int(time.time())
        for p in products:
            p.article_norm = p.article_norm or normalize_article(p.article)
            old = await self._one("SELECT id, in_stock FROM products WHERE url=?", (p.url,))
            vals = (
                p.name, p.brand, p.article, p.article_norm, p.price, p.price_text, int(p.in_stock),
                p.stock_text, p.image_url, p.truck_brand, p.model, p.unit,
                json.dumps(p.category_path, ensure_ascii=False), p.all_prices_url, now,
            )
            if old:
                await self.db.execute(
                    "UPDATE products SET name=?, brand=?, article=?, article_norm=?, price=?, price_text=?, "
                    "in_stock=?, stock_text=?, image_url=?, truck_brand=?, model=?, unit=?, category_path=?, "
                    "all_prices_url=?, updated_at=? WHERE id=?",
                    (*vals, old[0]),
                )
                p.id = old[0]
                if not old[1] and p.in_stock:
                    back_in_stock.append(old[0])
            else:
                cur = await self.db.execute(
                    "INSERT INTO products (name, brand, article, article_norm, price, price_text, in_stock, "
                    "stock_text, image_url, truck_brand, model, unit, category_path, all_prices_url, updated_at, url) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (*vals, p.url),
                )
                p.id = cur.lastrowid
        await self.db.commit()
        return back_in_stock

    async def get_product(self, product_id: int) -> Product | None:
        r = await self._one(f"SELECT {_COLS} FROM products WHERE id=?", (product_id,))
        return _row_to_product(r) if r else None

    async def get_products(self, ids: list[int]) -> list[Product]:
        if not ids:
            return []
        qs = ",".join("?" * len(ids))
        rows = await self._all(f"SELECT {_COLS} FROM products WHERE id IN ({qs})", ids)
        by_id = {r[0]: _row_to_product(r) for r in rows}
        return [by_id[i] for i in ids if i in by_id]

    async def count_products(self) -> int:
        r = await self._one("SELECT COUNT(*) FROM products")
        return r[0] if r else 0

    async def search_by_article(self, query: str, limit: int = 20) -> list[Product]:
        norm = normalize_article(query)
        if len(norm) < 3:
            return []
        rows = await self._all(
            f"SELECT {_COLS} FROM products WHERE article_norm=? ORDER BY in_stock DESC LIMIT ?", (norm, limit)
        )
        if not rows:
            rows = await self._all(
                f"SELECT {_COLS} FROM products WHERE article_norm LIKE ? ORDER BY in_stock DESC, "
                f"length(article_norm) LIMIT ?",
                (f"%{norm}%", limit),
            )
        return [_row_to_product(r) for r in rows]

    async def search_text(
        self, query: str, limit: int = 10, offset: int = 0, truck_brand: str | None = None,
        in_stock_only: bool = False,
    ) -> tuple[list[Product], int]:
        """Полнотекстовый поиск. Возвращает (страница товаров, всего найдено)."""
        for q in (fts_query(query), fts_query_any(query)):
            if not q:
                return [], 0
            where = "products_fts MATCH ?"
            args: list = [q]
            if truck_brand:
                where += " AND p.truck_brand = ?"
                args.append(truck_brand)
            if in_stock_only:
                where += " AND p.in_stock = 1"
            base = f"FROM products_fts JOIN products p ON p.id = products_fts.rowid WHERE {where}"
            total_row = await self._one(f"SELECT COUNT(*) {base}", args)
            total = total_row[0] if total_row else 0
            if total:
                cols = ", ".join(f"p.{c.strip()}" for c in _COLS.split(","))
                rows = await self._all(
                    f"SELECT {cols} {base} ORDER BY p.in_stock DESC, bm25(products_fts) LIMIT ? OFFSET ?",
                    [*args, limit, offset],
                )
                return [_row_to_product(r) for r in rows], total
        return [], 0

    async def search(self, query: str, limit: int = 10, offset: int = 0) -> tuple[list[Product], int]:
        """Умный поиск: сначала по артикулу, затем полнотекстовый."""
        by_art = await self.search_by_article(query, limit=50)
        if by_art:
            return by_art[offset: offset + limit], len(by_art)
        return await self.search_text(query, limit=limit, offset=offset)

    # ---------- catalog navigation ----------
    async def list_truck_brands(self) -> list[tuple[str, int]]:
        rows = await self._all(
            "SELECT truck_brand, COUNT(*) FROM products WHERE truck_brand<>'' GROUP BY truck_brand "
            "ORDER BY COUNT(*) DESC"
        )
        return [(r[0], r[1]) for r in rows]

    async def list_models(self, truck_brand: str) -> list[tuple[str, int]]:
        rows = await self._all(
            "SELECT model, COUNT(*) FROM products WHERE truck_brand=? AND model<>'' GROUP BY model ORDER BY model",
            (truck_brand,),
        )
        return [(r[0], r[1]) for r in rows]

    async def list_units(self, truck_brand: str, model: str) -> list[tuple[str, int]]:
        rows = await self._all(
            "SELECT unit, COUNT(*) FROM products WHERE truck_brand=? AND model=? AND unit<>'' "
            "GROUP BY unit ORDER BY unit",
            (truck_brand, model),
        )
        return [(r[0], r[1]) for r in rows]

    async def list_products(
        self, truck_brand: str, model: str = "", unit: str = "", limit: int = 10, offset: int = 0
    ) -> tuple[list[Product], int]:
        where, args = ["truck_brand=?"], [truck_brand]
        if model:
            where.append("model=?")
            args.append(model)
        if unit:
            where.append("unit=?")
            args.append(unit)
        w = " AND ".join(where)
        total = (await self._one(f"SELECT COUNT(*) FROM products WHERE {w}", args))[0]
        rows = await self._all(
            f"SELECT {_COLS} FROM products WHERE {w} ORDER BY in_stock DESC, name LIMIT ? OFFSET ?",
            [*args, limit, offset],
        )
        return [_row_to_product(r) for r in rows], total

    async def find_analogs(self, product_id: int, limit: int = 6) -> list[Product]:
        """Похожие товары: тот же артикул у других брендов или то же название в том же узле."""
        p = await self.get_product(product_id)
        if not p:
            return []
        out: list[Product] = []
        if p.article_norm:
            out = [x for x in await self.search_by_article(p.article_norm, limit=limit + 1) if x.id != p.id]
        if len(out) < limit:
            words = " ".join(p.name.split()[:3])
            found, _ = await self.search_text(words, limit=limit + 5)
            seen = {p.id, *(x.id for x in out)}
            out += [x for x in found if x.id not in seen]
        return out[:limit]

    # ---------- users ----------
    async def touch_user(self, user_id: int, username: str | None, first_name: str | None) -> None:
        now = int(time.time())
        await self.db.execute(
            "INSERT INTO users(user_id, username, first_name, created_at, last_seen) VALUES (?,?,?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET username=excluded.username, first_name=excluded.first_name, "
            "last_seen=excluded.last_seen",
            (user_id, username or "", first_name or "", now, now),
        )
        await self.db.commit()

    # ---------- user lists (favorites / compare / subscriptions) ----------
    async def _toggle(self, table: str, user_id: int, product_id: int) -> bool:
        """Переключает наличие товара в списке. Возвращает True, если товар теперь в списке."""
        r = await self._one(f"SELECT 1 FROM {table} WHERE user_id=? AND product_id=?", (user_id, product_id))
        if r:
            await self.db.execute(f"DELETE FROM {table} WHERE user_id=? AND product_id=?", (user_id, product_id))
            await self.db.commit()
            return False
        await self.db.execute(
            f"INSERT INTO {table}(user_id, product_id, created_at) VALUES (?,?,?)",
            (user_id, product_id, int(time.time())),
        )
        await self.db.commit()
        return True

    async def _list(self, table: str, user_id: int) -> list[Product]:
        rows = await self._all(
            f"SELECT product_id FROM {table} WHERE user_id=? ORDER BY created_at DESC", (user_id,)
        )
        return await self.get_products([r[0] for r in rows])

    async def _has(self, table: str, user_id: int, product_id: int) -> bool:
        return bool(await self._one(f"SELECT 1 FROM {table} WHERE user_id=? AND product_id=?", (user_id, product_id)))

    async def toggle_favorite(self, user_id: int, product_id: int) -> bool:
        return await self._toggle("favorites", user_id, product_id)

    async def list_favorites(self, user_id: int) -> list[Product]:
        return await self._list("favorites", user_id)

    async def is_favorite(self, user_id: int, product_id: int) -> bool:
        return await self._has("favorites", user_id, product_id)

    async def toggle_compare(self, user_id: int, product_id: int) -> bool:
        """Добавляет в сравнение (не более COMPARE_LIMIT, старые вытесняются)."""
        added = await self._toggle("compare", user_id, product_id)
        if added:
            await self.db.execute(
                "DELETE FROM compare WHERE user_id=? AND product_id NOT IN "
                "(SELECT product_id FROM compare WHERE user_id=? ORDER BY created_at DESC LIMIT ?)",
                (user_id, user_id, COMPARE_LIMIT),
            )
            await self.db.commit()
        return added

    async def list_compare(self, user_id: int) -> list[Product]:
        return await self._list("compare", user_id)

    async def clear_compare(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM compare WHERE user_id=?", (user_id,))
        await self.db.commit()

    async def toggle_subscription(self, user_id: int, product_id: int) -> bool:
        return await self._toggle("subscriptions", user_id, product_id)

    async def is_subscribed(self, user_id: int, product_id: int) -> bool:
        return await self._has("subscriptions", user_id, product_id)

    async def pop_subscribers(self, product_id: int) -> list[int]:
        """Возвращает подписчиков товара и удаляет подписки (уведомление отправляется один раз)."""
        rows = await self._all("SELECT user_id FROM subscriptions WHERE product_id=?", (product_id,))
        await self.db.execute("DELETE FROM subscriptions WHERE product_id=?", (product_id,))
        await self.db.commit()
        return [r[0] for r in rows]

    # ---------- cart ----------
    async def cart_add(self, user_id: int, product_id: int, qty: int = 1) -> int:
        await self.db.execute(
            "INSERT INTO cart(user_id, product_id, qty) VALUES (?,?,?) "
            "ON CONFLICT(user_id, product_id) DO UPDATE SET qty = cart.qty + excluded.qty",
            (user_id, product_id, qty),
        )
        await self.db.commit()
        r = await self._one("SELECT qty FROM cart WHERE user_id=? AND product_id=?", (user_id, product_id))
        return r[0] if r else 0

    async def cart_set_qty(self, user_id: int, product_id: int, qty: int) -> None:
        if qty <= 0:
            await self.db.execute("DELETE FROM cart WHERE user_id=? AND product_id=?", (user_id, product_id))
        else:
            await self.db.execute(
                "UPDATE cart SET qty=? WHERE user_id=? AND product_id=?", (qty, user_id, product_id)
            )
        await self.db.commit()

    async def cart_list(self, user_id: int) -> list[CartItem]:
        rows = await self._all("SELECT product_id, qty FROM cart WHERE user_id=? ORDER BY rowid", (user_id,))
        prods = {p.id: p for p in await self.get_products([r[0] for r in rows])}
        return [CartItem(prods[r[0]], r[1]) for r in rows if r[0] in prods]

    async def cart_clear(self, user_id: int) -> None:
        await self.db.execute("DELETE FROM cart WHERE user_id=?", (user_id,))
        await self.db.commit()

    # ---------- leads & stats ----------
    async def save_lead(self, user_id: int, kind: str, payload: dict) -> int:
        cur = await self.db.execute(
            "INSERT INTO leads(user_id, kind, payload, created_at) VALUES (?,?,?,?)",
            (user_id, kind, json.dumps(payload, ensure_ascii=False), int(time.time())),
        )
        await self.db.commit()
        return cur.lastrowid

    async def set_meta(self, key: str, value: str) -> None:
        await self.db.execute(
            "INSERT INTO meta(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, value),
        )
        await self.db.commit()

    async def get_meta(self, key: str) -> str | None:
        r = await self._one("SELECT value FROM meta WHERE key=?", (key,))
        return r[0] if r else None

    async def stats(self) -> dict:
        day = int(time.time()) - 86400
        q = lambda sql, a=(): self._one(sql, a)  # noqa: E731
        return {
            "products": (await q("SELECT COUNT(*) FROM products"))[0],
            "in_stock": (await q("SELECT COUNT(*) FROM products WHERE in_stock=1"))[0],
            "users": (await q("SELECT COUNT(*) FROM users"))[0],
            "active_24h": (await q("SELECT COUNT(*) FROM users WHERE last_seen>?", (day,)))[0],
            "leads": (await q("SELECT COUNT(*) FROM leads"))[0],
            "leads_24h": (await q("SELECT COUNT(*) FROM leads WHERE created_at>?", (day,)))[0],
            "subscriptions": (await q("SELECT COUNT(*) FROM subscriptions"))[0],
            "last_crawl": await self.get_meta("last_crawl"),
        }
