"""Модели данных, общие для всех модулей."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Product:
    url: str                      # абсолютный URL карточки на bigfura.ru (уникален)
    name: str
    brand: str = ""               # производитель: STARTEC, SAF, ...
    article: str = ""             # артикул как на сайте: INF1110
    article_norm: str = ""        # нормализованный: только A-Z0-9 в верхнем регистре
    price: float | None = None    # None -> «Уточните у менеджера»
    price_text: str = ""          # исходный текст цены
    in_stock: bool = False        # True = «В наличии», False = «Под заказ»
    stock_text: str = ""
    image_url: str = ""
    truck_brand: str = ""         # Марка из хлебных крошек: DAF, MAN, SITRAK, BPW...
    model: str = ""               # Модель: DAF XF106
    unit: str = ""                # Узел: «Фильтры DAF XF106»
    category_path: list[str] = field(default_factory=list)  # полный путь крошек
    all_prices_url: str = ""      # /parts/BRAND/ARTICLE (только как ссылка для пользователя)
    id: int | None = None

    @property
    def price_display(self) -> str:
        if self.price is None:
            return "Уточните у менеджера"
        return f"{self.price:,.0f} ₽".replace(",", " ")


@dataclass
class CartItem:
    product: Product
    qty: int = 1


@dataclass
class Lead:
    """Заявка менеджеру."""
    user_id: int
    username: str
    name: str
    phone: str
    store: str                    # «Химки» | «Мытищи»
    kind: str = "order"           # order | vin | question
    comment: str = ""
    items: list[CartItem] = field(default_factory=list)
    vin: str = ""
