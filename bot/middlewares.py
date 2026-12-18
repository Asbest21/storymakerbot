# bot/middlewares.py
# Middleware для инъекции async-сессии БД в каждый хендлер aiogram.

from __future__ import annotations
from typing import Any, Awaitable, Callable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from database import AsyncSessionLocal


class DbSessionMiddleware(BaseMiddleware):
    """Открывает AsyncSession и кладёт в data['db']."""

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with AsyncSessionLocal() as session:
            data["db"] = session
            try:
                result = await handler(event, data)
                await session.commit()
                return result
            except Exception:
                await session.rollback()
                raise
