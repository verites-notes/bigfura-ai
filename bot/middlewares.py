"""Мидлвари: регистрация пользователей."""
from __future__ import annotations

import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User

from db.repo import Repo


class UserMiddleware(BaseMiddleware):
    def __init__(self, repo: Repo):
        self.repo = repo
        self._seen: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        if user:
            now = time.monotonic()
            if now - self._seen.get(user.id, 0) > 60:  # обновляем last_seen не чаще раза в минуту
                self._seen[user.id] = now
                await self.repo.touch_user(user.id, user.username, user.first_name)
        return await handler(event, data)
