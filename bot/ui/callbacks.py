"""Фабрики CallbackData. Все значения укладываются в 64 байта."""
from aiogram.filters.callback_data import CallbackData


class MenuCb(CallbackData, prefix="m"):
    action: str  # home|search|catalog|ai|vin|fav|compare|cart|contacts|help


class CatCb(CallbackData, prefix="c"):
    level: str  # brands|models|units|items
    b: int = -1
    m: int = -1
    u: int = -1
    page: int = 0


class ProductCb(CallbackData, prefix="p"):
    action: str  # open|fav|cmp|cart|sub|analogs|ask
    pid: int


class PageCb(CallbackData, prefix="pg"):
    kind: str  # search|fav|ai
    page: int


class CartCb(CallbackData, prefix="ct"):
    action: str  # inc|dec|del|clear|checkout|show
    pid: int = 0


class StoreCb(CallbackData, prefix="st"):
    store: str  # khimki|mytishchi


class LeadCb(CallbackData, prefix="ld"):
    action: str  # confirm|cancel|edit


class CompareCb(CallbackData, prefix="cmp"):
    action: str  # show|clear


class AdminCb(CallbackData, prefix="adm"):
    action: str  # stats|crawl


# Литеральные callback_data без полезной нагрузки
NOOP = "noop"
AI_RESET = "ai_reset"
LEAD_QUESTION = "lead_question"
