"""Нормализация артикулов и построение FTS-запросов."""
from __future__ import annotations

import re

_CYR_TO_LAT = str.maketrans({
    # кириллица, похожая на латиницу, часто встречается в набранных артикулах
    "А": "A", "В": "B", "Е": "E", "К": "K", "М": "M", "Н": "H", "О": "O",
    "Р": "P", "С": "C", "Т": "T", "Х": "X", "У": "Y",
})

_RU_ENDINGS = (
    "иями", "ями", "ами", "ого", "его", "ому", "ему", "ыми", "ими", "ая", "яя", "ое", "ее",
    "ые", "ие", "ой", "ей", "ий", "ый", "ов", "ев", "ам", "ям", "ах", "ях", "ом", "ем",
    "а", "я", "ы", "и", "у", "ю", "е", "о", "ь",
)

_WORD_RE = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")

# Бренды и синонимы, которые часто пишут по-русски
SYNONYMS = {
    "ман": "man", "даф": "daf", "вольво": "volvo", "скания": "scania",
    "мерседес": "mercedes", "мерс": "mercedes", "рено": "renault", "ивеко": "iveco",
    "камаз": "kamaz", "ситрак": "sitrak", "шакман": "shacman", "шахман": "shacman",
    "бпв": "bpw", "саф": "saf", "фитинг": "фитинг",
}


def normalize_article(raw: str) -> str:
    """'inf.11-10 ' -> 'INF1110'; кириллические двойники заменяются латиницей."""
    s = (raw or "").upper().translate(_CYR_TO_LAT)
    return re.sub(r"[^A-Z0-9]", "", s)


def looks_like_article(q: str) -> bool:
    """Эвристика: в запросе есть цифры и нет пробелов (или он короткий) — похоже на артикул."""
    q = q.strip()
    if not q or len(q) > 40:
        return False
    has_digit = any(c.isdigit() for c in q)
    words = q.split()
    return has_digit and len(words) <= 2 and len(normalize_article(q)) >= 4


def stem_ru(word: str) -> str:
    w = word.lower().replace("ё", "е")
    if len(w) <= 4 or not re.search(r"[а-я]", w):
        return w
    for end in _RU_ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            return w[: -len(end)]
    return w


def fts_query(text: str) -> str:
    """Превращает пользовательский текст в FTS5-запрос с префиксным поиском по основам.

    'тормозные колодки DAF' -> '"тормозн"* AND "колодк"* AND "daf"*'
    """
    tokens: list[str] = []
    for raw in _WORD_RE.findall(text or ""):
        w = raw.lower()
        w = SYNONYMS.get(w, w)
        if len(w) < 2:
            continue
        tokens.append(f'"{stem_ru(w)}"*')
    return " AND ".join(tokens)


def fts_query_any(text: str) -> str:
    """Тот же запрос, но через OR — для запасного поиска, если AND ничего не нашёл."""
    q = fts_query(text)
    return q.replace(" AND ", " OR ")
