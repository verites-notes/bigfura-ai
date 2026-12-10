"""AI-ассистент «Бигфура»: цикл tool use на Anthropic Messages API."""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

import anthropic

from ai.prompts import SYSTEM_PROMPT
from ai.tools import TOOLS, ToolError, ToolExecutor
from db.models import Product

log = logging.getLogger(__name__)

MAX_ITERATIONS = 6
MAX_TOKENS = 1500
MAX_REPLY_LEN = 3800
MAX_PRODUCTS = 5
EMPTY_REPLY = "Не удалось сформулировать ответ. Переформулируйте вопрос или напишите менеджеру."


class AssistantError(Exception):
    """Ошибка AI-ассистента с сообщением, пригодным для показа пользователю."""


@dataclass
class AssistantReply:
    text: str
    product_ids: list[int] = field(default_factory=list)
    wants_manager: bool = False


# --------------------------------------------------------------------------- sanitizer

_ALLOWED = {"b", "i", "u", "s", "code", "a", "blockquote"}
_ALIASES = {"strong": "b", "em": "i", "ins": "u", "strike": "s", "del": "s"}
_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)((?:\s[^<>]*)?)\s*/?>")
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_BOLD_MD_RE = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", re.S)
_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$", re.M)
_AMP_RE = re.compile(r"&(?!(?:amp|lt|gt|quot|#\d{1,6}|#x[0-9a-fA-F]{1,6});)")
_HREF_RE = re.compile(r"""href\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)
_ENTITY_TAIL_RE = re.compile(r"&[#a-zA-Z0-9]*$")


def _escape_text(s: str) -> str:
    return _AMP_RE.sub("&amp;", s).replace("<", "&lt;").replace(">", "&gt;")


def _safe_href(attrs: str) -> str | None:
    m = _HREF_RE.search(attrs)
    if not m:
        return None
    href = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
    if not re.match(r"(?i)^(https?://|tg://|mailto:)", href):
        return None
    href = href.replace("&quot;", '"')
    return _AMP_RE.sub("&amp;", href).replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")


def sanitize_telegram_html(text: str, limit: int = MAX_REPLY_LEN) -> str:
    """Оставляет только теги Telegram HTML, экранирует остальное, закрывает теги, режет по длине."""
    if not text:
        return ""
    text = _BR_RE.sub("\n", text.replace("\r\n", "\n"))
    text = _BOLD_MD_RE.sub(r"<b>\1</b>", text)
    text = _HEADING_RE.sub(r"<b>\1</b>", text)

    out: list[str] = []
    size = 0
    stack: list[str] = []

    def closers_len() -> int:
        return sum(len(t) + 3 for t in stack)

    truncated = False
    pos = 0

    def add_text(raw: str) -> bool:
        """Добавляет текст; False, если упёрлись в лимит."""
        nonlocal size
        esc = _escape_text(raw)
        room = limit - size - closers_len() - 1  # 1 — место под «…»
        if len(esc) <= room:
            out.append(esc)
            size += len(esc)
            return True
        cut = esc[: max(room, 0)]
        cut = _ENTITY_TAIL_RE.sub("", cut)
        sp = max(cut.rfind(" "), cut.rfind("\n"))
        if sp > len(cut) * 0.6:
            cut = cut[:sp]
        cut = cut.rstrip()
        out.append(cut)
        size += len(cut)
        return False

    for m in _TAG_RE.finditer(text):
        if m.start() > pos and not add_text(text[pos:m.start()]):
            truncated = True
            break
        pos = m.end()
        closing, name, attrs = m.group(1), m.group(2).lower(), m.group(3) or ""
        name = _ALIASES.get(name, name)
        if name not in _ALLOWED:
            # неразрешённый тег показываем как текст (экранированный)
            if not add_text(m.group(0)):
                truncated = True
                break
            continue
        if closing:
            if name not in stack:
                continue  # лишний закрывающий тег
            while stack:
                t = stack.pop()
                out.append(f"</{t}>")
                size += len(t) + 3
                if t == name:
                    break
            continue
        if name == "a":
            href = _safe_href(attrs)
            if href is None:
                continue  # ссылка без валидного href — просто пропускаем тег
            tag = f'<a href="{href}">'
        else:
            tag = f"<{name}>"
        if size + len(tag) + closers_len() + len(name) + 3 + 1 > limit:
            truncated = True
            break
        out.append(tag)
        size += len(tag)
        stack.append(name)
    else:
        if pos < len(text) and not add_text(text[pos:]):
            truncated = True

    if truncated:
        out.append("…")
    while stack:
        out.append(f"</{stack.pop()}>")
    return "".join(out).strip()


# --------------------------------------------------------------------------- assistant


def _block_to_param(block: Any) -> dict:
    """Блок ответа -> параметр сообщения (thinking/text/tool_use возвращаем как есть)."""
    if hasattr(block, "model_dump"):
        return block.model_dump(exclude_none=True)
    btype = getattr(block, "type", None)
    if btype == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": "text", "text": getattr(block, "text", "")}


def _article_norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


class Assistant:
    def __init__(self, repo, api_key: str, model: str, history_limit: int = 12, client=None):
        self.repo = repo
        self.model = model
        self.history_limit = max(2, history_limit)
        self.executor = ToolExecutor(repo)
        self._history: dict[int, list[dict]] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._api_key = api_key
        self._client = client
        if self._client is None and api_key:
            self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=60.0)

    # ----- public
    @property
    def enabled(self) -> bool:
        return bool(self._api_key) or self._client is not None

    def reset(self, user_id: int) -> None:
        self._history.pop(user_id, None)

    def history(self, user_id: int) -> list[dict]:
        return list(self._history.get(user_id, []))

    async def ask(self, user_id: int, text: str, context_product_id: int | None = None) -> AssistantReply:
        if not self.enabled or self._client is None:
            raise AssistantError("AI-ассистент не настроен (нет ключа API). Обратитесь к менеджеру.")
        lock = self._locks.setdefault(user_id, asyncio.Lock())
        async with lock:
            return await self._ask(user_id, text, context_product_id)

    # ----- internals
    async def _ask(self, user_id: int, text: str, context_product_id: int | None) -> AssistantReply:
        user_text = text.strip()
        if context_product_id is not None:
            p = await self.repo.get_product(context_product_id)
            if p:
                user_text = (
                    f"[Контекст: клиент смотрит товар id={p.id}: {p.name}; артикул {p.article or '—'}; "
                    f"бренд {p.brand or '—'}; цена: {p.price_display}; "
                    f"{'в наличии' if p.in_stock else 'под заказ'}; {p.url}]\n\n{user_text}"
                )
        messages: list[dict] = [*self._history.get(user_id, []), {"role": "user", "content": user_text}]
        final_text, found_ids, wants_manager = await self._run_loop(messages)

        safe = sanitize_telegram_html(final_text) or EMPTY_REPLY
        product_ids = await self._pick_products(final_text, found_ids)

        # в историю — только текст пользователя и финальный текст ассистента
        hist = self._history.setdefault(user_id, [])
        hist.append({"role": "user", "content": user_text})
        hist.append({"role": "assistant", "content": safe})
        self._trim(hist)
        return AssistantReply(text=safe, product_ids=product_ids, wants_manager=wants_manager)

    async def _run_tool(self, name: str, args: dict, found_ids: list[int]) -> tuple[str, bool, bool]:
        """Выполняет инструмент. Возвращает (результат, is_error, wants_manager)."""
        try:
            res, ids, mgr = await self.executor.execute(name, args or {})
            for pid in ids:
                if pid not in found_ids:
                    found_ids.append(pid)
            return res, False, mgr
        except ToolError as e:
            return str(e), True, False
        except Exception as e:  # noqa: BLE001 — ошибка БД и т.п. не должна ронять диалог
            log.exception("tool %s failed", name)
            return f"Внутренняя ошибка инструмента: {e}", True, False

    async def _run_loop(self, messages: list[dict]) -> tuple[str, list[int], bool]:
        """Цикл tool use (Anthropic Messages API). Возвращает (текст, найденные id, нужен менеджер)."""
        found_ids: list[int] = []
        wants_manager = False
        final_text = ""

        for i in range(MAX_ITERATIONS):
            last = i == MAX_ITERATIONS - 1
            resp = await self._call(messages, no_tools=last)
            if resp.stop_reason == "refusal":
                final_text = "Не могу помочь с этим запросом. Задайте вопрос по запчастям или обратитесь к менеджеру."
                break
            tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            if resp.stop_reason != "tool_use" or not tool_uses or last:
                final_text = "".join(
                    getattr(b, "text", "") for b in resp.content if getattr(b, "type", None) == "text"
                ).strip()
                break
            messages.append({"role": "assistant", "content": [_block_to_param(b) for b in resp.content]})
            results = []
            for tu in tool_uses:  # все tool_result — одним user-сообщением
                res, is_err, mgr = await self._run_tool(tu.name, tu.input, found_ids)
                wants_manager = wants_manager or mgr
                item = {"type": "tool_result", "tool_use_id": tu.id, "content": res}
                if is_err:
                    item["is_error"] = True
                results.append(item)
            messages.append({"role": "user", "content": results})
        return final_text, found_ids, wants_manager

    def _trim(self, hist: list[dict]) -> None:
        """Обрезает историю до history_limit, начиная всегда с user (пары не рвутся)."""
        if len(hist) > self.history_limit:
            del hist[: len(hist) - self.history_limit]
        while hist and hist[0]["role"] != "user":
            del hist[0]

    async def _call(self, messages: list[dict], no_tools: bool):
        # Prompt caching: тулзы -> system -> messages. Брейкпоинты на последнем tool и на system.
        tools = [dict(t) for t in TOOLS]
        tools[-1]["cache_control"] = {"type": "ephemeral"}
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=MAX_TOKENS,
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            tools=tools,
            messages=messages,
            output_config={"effort": "low"},
        )
        if no_tools:
            kwargs["tool_choice"] = {"type": "none"}
        try:
            return await self._client.messages.create(**kwargs)
        except anthropic.APITimeoutError as e:
            raise AssistantError("AI-ассистент долго не отвечает. Попробуйте ещё раз чуть позже.") from e
        except anthropic.AuthenticationError as e:
            log.error("Anthropic auth error: %s", e)
            raise AssistantError("AI-ассистент временно недоступен (ошибка авторизации).") from e
        except anthropic.RateLimitError as e:
            raise AssistantError("AI-ассистент сейчас перегружен. Попробуйте через минуту.") from e
        except anthropic.APIConnectionError as e:
            raise AssistantError("Нет связи с AI-сервисом. Попробуйте позже.") from e
        except anthropic.APIError as e:
            log.error("Anthropic API error: %s", e)
            raise AssistantError("AI-ассистент временно недоступен. Попробуйте позже.") from e

    async def _pick_products(self, final_text: str, found_ids: list[int]) -> list[int]:
        if not found_ids:
            return []
        products = await self.repo.get_products(found_ids)
        norm_text = _article_norm(final_text)
        low = final_text.lower()

        def mentioned(p: Product) -> bool:
            if p.article_norm and len(p.article_norm) >= 3 and p.article_norm in norm_text:
                return True
            if p.url and p.url.lower() in low:
                return True
            return bool(re.search(rf"(?:\bid|#)\s*[:=]?\s*{p.id}\b", low))

        first = [p.id for p in products if mentioned(p)]
        rest = [p.id for p in products if p.id not in first]
        return (first + rest)[:MAX_PRODUCTS]
