"""Бэкенд AI-ассистента для OpenAI-совместимых API (/v1/chat/completions с tools).

Используется, например, с anymodel.org: AI_PROVIDER=openai, OPENAI_BASE_URL=https://anymodel.org/v1.
"""
from __future__ import annotations

import json
import logging
from typing import Any

import httpx

from ai.assistant import MAX_ITERATIONS, MAX_TOKENS, Assistant, AssistantError
from ai.prompts import SYSTEM_PROMPT
from ai.tools import TOOLS

log = logging.getLogger(__name__)

# Схемы инструментов в формате OpenAI function calling (из общих определений TOOLS)
OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]},
    }
    for t in TOOLS
]


class OpenAICompatAssistant(Assistant):
    def __init__(
        self, repo, api_key: str, model: str, base_url: str, history_limit: int = 12,
        reasoning_effort: str | None = None, client: httpx.AsyncClient | None = None, timeout: float = 90.0,
    ):
        super().__init__(repo, api_key="", model=model, history_limit=history_limit, client=None)
        self._api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.reasoning_effort = reasoning_effort
        self._http = client or httpx.AsyncClient(timeout=timeout)
        self._client = self._http if api_key else None  # для проверки enabled/ask в базовом классе

    async def _run_loop(self, messages: list[dict]) -> tuple[str, list[int], bool]:
        msgs: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}, *messages]
        found_ids: list[int] = []
        wants_manager = False

        for i in range(MAX_ITERATIONS):
            last = i == MAX_ITERATIONS - 1
            data = await self._post(msgs, no_tools=last)
            try:
                choice = data["choices"][0]
                msg = choice["message"]
            except (KeyError, IndexError, TypeError) as e:
                log.error("unexpected AI response: %s", str(data)[:500])
                raise AssistantError("AI-ассистент вернул неожиданный ответ. Попробуйте ещё раз.") from e

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls or last:
                if msg.get("refusal"):
                    return ("Не могу помочь с этим запросом. Задайте вопрос по запчастям "
                            "или обратитесь к менеджеру."), found_ids, wants_manager
                return (msg.get("content") or "").strip(), found_ids, wants_manager

            msgs.append({"role": "assistant", "content": msg.get("content"), "tool_calls": tool_calls})
            for tc in tool_calls:
                fn = tc.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                    if not isinstance(args, dict):
                        raise ValueError("arguments must be an object")
                except ValueError as e:
                    res, mgr = f"Некорректные аргументы инструмента: {e}", False
                else:
                    res, is_err, mgr = await self._run_tool(fn.get("name", ""), args, found_ids)
                    if is_err:
                        res = f"ОШИБКА: {res}"
                wants_manager = wants_manager or mgr
                msgs.append({"role": "tool", "tool_call_id": tc.get("id", ""), "content": res})
        return "", found_ids, wants_manager

    async def _post(self, msgs: list[dict], no_tools: bool) -> dict:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": msgs,
            "tools": OPENAI_TOOLS,
            "tool_choice": "none" if no_tools else "auto",
            "max_completion_tokens": MAX_TOKENS * 3,  # часть бюджета уходит на рассуждения модели
        }
        if self.reasoning_effort:
            body["reasoning_effort"] = self.reasoning_effort
        try:
            r = await self._http.post(
                f"{self.base_url}/chat/completions", json=body,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        except httpx.TimeoutException as e:
            raise AssistantError("AI-ассистент долго не отвечает. Попробуйте ещё раз чуть позже.") from e
        except httpx.HTTPError as e:
            raise AssistantError("Нет связи с AI-сервисом. Попробуйте позже.") from e
        if r.status_code in (401, 403):
            log.error("AI auth error %s: %s", r.status_code, r.text[:300])
            raise AssistantError("AI-ассистент временно недоступен (ошибка авторизации).")
        if r.status_code == 429:
            raise AssistantError("AI-ассистент сейчас перегружен. Попробуйте через минуту.")
        if r.status_code >= 400:
            log.error("AI API error %s: %s", r.status_code, r.text[:500])
            raise AssistantError("AI-ассистент временно недоступен. Попробуйте позже.")
        return r.json()
