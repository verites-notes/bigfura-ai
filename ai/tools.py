"""Инструменты для Claude: определения (JSON schema) и исполнитель против Repo."""
from __future__ import annotations

import json
from typing import Any

from db.models import Product

MAX_LIMIT = 10

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_products",
        "description": (
            "Поиск товаров в каталоге bigfura.ru по артикулу (например INF1110) или по названию/описанию "
            "(например «фильтр масляный DAF XF106», «подушка кабины»). Возвращает до 10 товаров."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Артикул или слова из названия товара"},
                "truck_brand": {"type": "string", "description": "Марка грузовика/оси: DAF, MAN, Volvo, SAF, BPW..."},
                "in_stock_only": {"type": "boolean", "description": "Только товары в наличии"},
                "limit": {"type": "integer", "description": "Сколько вернуть (1-10, по умолчанию 6)"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_product",
        "description": "Подробная информация о товаре по его id из результатов поиска.",
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "integer"}},
            "required": ["product_id"],
        },
    },
    {
        "name": "list_catalog",
        "description": (
            "Навигация по каталогу. Без параметров — марки с количеством товаров; "
            "с truck_brand — модели; с truck_brand и model — узлы (категории)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "truck_brand": {"type": "string"},
                "model": {"type": "string", "description": "Точное название модели из list_catalog"},
            },
        },
    },
    {
        "name": "list_products_in_category",
        "description": "Список товаров марки (и, опционально, модели и узла). Названия берите из list_catalog.",
        "input_schema": {
            "type": "object",
            "properties": {
                "truck_brand": {"type": "string"},
                "model": {"type": "string"},
                "unit": {"type": "string", "description": "Точное название узла"},
                "limit": {"type": "integer", "description": "1-10, по умолчанию 6"},
            },
            "required": ["truck_brand"],
        },
    },
    {
        "name": "find_analogs",
        "description": "Найти аналоги/похожие товары для товара по id.",
        "input_schema": {
            "type": "object",
            "properties": {"product_id": {"type": "integer"}},
            "required": ["product_id"],
        },
    },
    {
        "name": "request_manager",
        "description": (
            "Показать клиенту под ответом кнопки «Оставить заявку менеджеру» и «Подбор по VIN» "
            "(нужен подбор по VIN, оформление заказа, согласование цены/доставки, сложный случай). "
            "Менеджеру НИЧЕГО не отправляет: заявку клиент оформляет сам по кнопке."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"reason": {"type": "string", "description": "Коротко: зачем нужен менеджер"}},
            "required": ["reason"],
        },
    },
]


def product_to_dict(p: Product) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": p.id,
        "name": p.name,
        "brand": p.brand,
        "article": p.article,
        "price_display": p.price_display,
        "in_stock": p.in_stock,
        "model": p.model,
        "unit": p.unit,
        "url": p.url,
    }
    return {k: v for k, v in d.items() if v not in ("", None) or k in ("price_display", "in_stock")}


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _limit(v: Any, default: int = 6) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = default
    return max(1, min(MAX_LIMIT, n))


class ToolError(Exception):
    pass


class ToolExecutor:
    def __init__(self, repo):
        self.repo = repo

    async def execute(self, name: str, tool_input: dict) -> tuple[str, list[int], bool]:
        """Возвращает (результат JSON, найденные id товаров, нужен ли менеджер).

        Бросает ToolError при ошибке — вызывающий превращает её в tool_result с is_error.
        """
        tool_input = tool_input or {}
        handler = getattr(self, f"_t_{name}", None)
        if handler is None or name not in {t["name"] for t in TOOLS}:
            raise ToolError(f"Неизвестный инструмент: {name}")
        try:
            return await handler(tool_input)
        except ToolError:
            raise
        except (KeyError, TypeError, ValueError) as e:
            raise ToolError(f"Некорректные параметры: {e}") from e

    @staticmethod
    def _need(inp: dict, key: str) -> Any:
        v = inp.get(key)
        if v in (None, ""):
            raise ToolError(f"Не указан параметр {key}")
        return v

    @staticmethod
    def _products_result(products: list[Product], total: int | None = None) -> tuple[str, list[int], bool]:
        ids = [p.id for p in products if p.id is not None]
        payload: dict[str, Any] = {"count": len(products), "products": [product_to_dict(p) for p in products]}
        if total is not None and total > len(products):
            payload["total_found"] = total
        if not products:
            payload["note"] = "Ничего не найдено. Попробуйте другие слова, артикул или list_catalog."
        return _dump(payload), ids, False

    async def _t_search_products(self, inp: dict):
        query = str(self._need(inp, "query")).strip()
        limit = _limit(inp.get("limit"))
        brand = (inp.get("truck_brand") or "").strip() or None
        in_stock = bool(inp.get("in_stock_only"))
        found = await self.repo.search_by_article(query, limit=50)
        if brand:
            found = [p for p in found if p.truck_brand.lower() == brand.lower()]
        if in_stock:
            found = [p for p in found if p.in_stock]
        if found:
            return self._products_result(found[:limit], len(found))
        products, total = await self.repo.search_text(
            query, limit=limit, truck_brand=brand, in_stock_only=in_stock
        )
        return self._products_result(products, total)

    async def _t_get_product(self, inp: dict):
        pid = int(self._need(inp, "product_id"))
        p = await self.repo.get_product(pid)
        if not p:
            raise ToolError(f"Товар {pid} не найден")
        d = product_to_dict(p)
        d.update({"truck_brand": p.truck_brand, "stock_text": p.stock_text, "category_path": p.category_path,
                  "all_prices_url": p.all_prices_url})
        return _dump({k: v for k, v in d.items() if v not in ("", [], None)}), [pid], False

    async def _t_list_catalog(self, inp: dict):
        brand = (inp.get("truck_brand") or "").strip()
        model = (inp.get("model") or "").strip()
        if not brand:
            rows = await self.repo.list_truck_brands()
            return _dump({"brands": [{"name": n, "count": c} for n, c in rows]}), [], False
        if not model:
            rows = await self.repo.list_models(brand)
            return _dump({"truck_brand": brand, "models": [{"name": n, "count": c} for n, c in rows]}), [], False
        rows = await self.repo.list_units(brand, model)
        return _dump({"truck_brand": brand, "model": model,
                      "units": [{"name": n, "count": c} for n, c in rows]}), [], False

    async def _t_list_products_in_category(self, inp: dict):
        brand = str(self._need(inp, "truck_brand")).strip()
        products, total = await self.repo.list_products(
            brand, (inp.get("model") or "").strip(), (inp.get("unit") or "").strip(),
            limit=_limit(inp.get("limit")),
        )
        return self._products_result(products, total)

    async def _t_find_analogs(self, inp: dict):
        pid = int(self._need(inp, "product_id"))
        if not await self.repo.get_product(pid):
            raise ToolError(f"Товар {pid} не найден")
        return self._products_result(await self.repo.find_analogs(pid))

    async def _t_request_manager(self, inp: dict):
        reason = str(inp.get("reason") or "").strip()[:300]
        return _dump({"ok": True, "message": (
            "Под ответом будут кнопки «Оставить заявку менеджеру» и «Подбор по VIN». Менеджер НЕ уведомлён "
            "и сам НЕ свяжется. Не пиши, что менеджер подключён или перезвонит: предложи клиенту нажать "
            "кнопку и оставить заявку или позвонить в магазин."), "reason": reason}), [], True
