"""AI-ассистент: фабрика по настройкам провайдера."""
from __future__ import annotations


def create_assistant(repo, settings):
    from ai.assistant import Assistant

    if settings.ai_provider == "anthropic":
        return Assistant(repo, settings.anthropic_api_key, settings.anthropic_model, settings.ai_history_limit)
    from ai.openai_compat import OpenAICompatAssistant

    return OpenAICompatAssistant(
        repo, settings.openai_api_key, settings.openai_model, settings.openai_base_url,
        history_limit=settings.ai_history_limit, reasoning_effort=settings.openai_reasoning_effort or None,
    )
