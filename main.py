# main.py
# Точка входа: единый асинхронный процесс.
# Запускает FastAPI (uvicorn) + aiogram (webhook или polling) + APScheduler.
#
# Запуск:
#   pip install -r requirements.txt
#   python main.py

from __future__ import annotations
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from aiogram.webhook.aiohttp_server import SimpleRequestHandler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from config import settings
from database import init_db
from bot.bot import create_bot, create_dispatcher
from scheduler import create_scheduler
from api.router_user import router as user_router
from api.router_payment import router as payment_router, set_bot
from api.router_admin import router as admin_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ── Создаём глобальные объекты ─────────────────────────────────────────────
bot  = create_bot()
dp   = create_dispatcher(bot)
scheduler = create_scheduler(bot)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ──────────────────────────────────────────────────
    logger.info("Starting Storymaker…")

    # Создать директории
    Path(settings.MEDIA_DIR).mkdir(parents=True, exist_ok=True)

    # Инициализация БД
    await init_db()
    logger.info("Database initialized")

    # Передаём бота в payment-роутер
    set_bot(bot)

    # Запускаем APScheduler
    scheduler.start()
    logger.info("Scheduler started (interval=%ds)", settings.SCHEDULER_INTERVAL_SECONDS)

    if settings.use_webhook:
        # Webhook mode
        webhook_url = settings.webhook_url
        await bot.set_webhook(
            url=webhook_url,
            allowed_updates=dp.resolve_used_update_types(),
            drop_pending_updates=True,
        )
        logger.info("Webhook set: %s", webhook_url)
    else:
        # Polling mode (для разработки)
        asyncio.create_task(dp.start_polling(bot, handle_signals=False))
        logger.info("Polling started")

    yield

    # ── Shutdown ─────────────────────────────────────────────────
    logger.info("Shutting down…")
    scheduler.shutdown(wait=False)
    if settings.use_webhook:
        await bot.delete_webhook()
    await bot.session.close()
    logger.info("Shutdown complete")


# ── FastAPI приложение ────────────────────────────────────────────────────
app = FastAPI(
    title="Storymaker API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],           # В продакшне укажите конкретный домен
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── API роутеры ───────────────────────────────────────────────────────────
app.include_router(user_router)
app.include_router(payment_router)
app.include_router(admin_router)

# ── Webhook endpoint (если включён) ──────────────────────────────────────
if settings.use_webhook:
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler
    from aiogram.types import Update

    @app.post(settings.WEBHOOK_PATH)
    async def telegram_webhook(request):
        from fastapi import Request
        from aiogram.types import Update
        import json
        body = await request.body()
        update = Update.model_validate_json(body)
        await dp.feed_update(bot, update)
        return {"ok": True}

# ── Статика: Mini App и Admin Panel ──────────────────────────────────────
if os.path.isdir("static/app"):
    app.mount("/app", StaticFiles(directory="static/app", html=True), name="miniapp")
if os.path.isdir("static/admin"):
    app.mount("/admin", StaticFiles(directory="static/admin", html=True), name="admin")

# ── Health check ──────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok", "version": "1.0.0"}


# ── Запуск ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host=settings.APP_HOST,
        port=settings.APP_PORT,
        loop="asyncio",
        reload=False,
    )
