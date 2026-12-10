"""Настройки приложения из переменных окружения."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _ids(raw: str) -> list[int]:
    return [int(x) for x in raw.replace(" ", "").split(",") if x.strip().lstrip("-").isdigit()]


@dataclass(frozen=True)
class Settings:
    bot_token: str = os.getenv("BOT_TOKEN", "")
    # AI-провайдер: "openai" — любой OpenAI-совместимый API (anymodel.org и т.п.), "anthropic" — Claude API
    ai_provider: str = os.getenv("AI_PROVIDER", "openai").lower()
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "https://anymodel.org/v1")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "ag/gemini-3.5-flash-lite")
    openai_reasoning_effort: str = os.getenv("OPENAI_REASONING_EFFORT", "")
    anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
    anthropic_model: str = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
    manager_chat_id: int = int(os.getenv("MANAGER_CHAT_ID", "0") or 0)
    admin_ids: list[int] = field(default_factory=lambda: _ids(os.getenv("ADMIN_IDS", "")))
    db_path: str = os.getenv("DB_PATH", "data/bigfura.db")
    site_url: str = os.getenv("SITE_URL", "https://bigfura.ru")
    crawl_rps: float = float(os.getenv("CRAWL_RPS", "1.5"))
    crawl_hour: int = int(os.getenv("CRAWL_HOUR", "4"))  # ежедневный переобход, час (UTC)
    ai_history_limit: int = int(os.getenv("AI_HISTORY_LIMIT", "12"))


settings = Settings()
