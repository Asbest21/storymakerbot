# bot/bot.py
# Инициализация aiogram Bot и Dispatcher.
# Подключение всех хендлеров и middleware.

from __future__ import annotations
import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

from config import settings
from bot.middlewares import DbSessionMiddleware
from bot.handlers import start, business, payments, admin as admin_handler

logger = logging.getLogger(__name__)


def create_bot() -> Bot:
    return Bot(
        token=settings.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


def create_dispatcher(bot: Bot) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    # ── Middleware ────────────────────────────────────────────────
    dp.update.middleware(DbSessionMiddleware())

    # ── Хендлеры ─────────────────────────────────────────────────
    dp.include_router(start.router)
    dp.include_router(business.router)
    dp.include_router(payments.router)
    dp.include_router(admin_handler.router)

    logger.info("Dispatcher configured with %d routers", len(dp.sub_routers))
    return dp
