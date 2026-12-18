# main.py
# Точка входа: единый асинхронный процесс.
# Запускает FastAPI (uvicorn) + aiogram 3.x (webhook или polling) + APScheduler.
#
# Совместимость проверена с:
#   aiogram==3.13.x, fastapi==0.115.x, sqlalchemy==2.0.x, pydantic-settings==2.6.x
#
# Запуск:
#   pip install -r requirements.txt
#   python main.py
from fastapi.responses import RedirectResponse

@app.get("/")
async def root():
    return RedirectResponse(url="/app/")

from __future__ import annotations
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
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

# ── Создаём директории ДО любых импортов, работающих с ФС ─────────────────
# Критично для Docker: контейнер стартует в пустой ФС
os.makedirs("data", exist_ok=True)
os.makedirs("static/media", exist_ok=True)
os.makedirs("static/app", exist_ok=True)
os.makedirs("static/admin", exist_ok=True)
logger.info("Directories ensured: data/, static/media/, static/app/, static/admin/")

# ── Создаём глобальные объекты ─────────────────────────────────────────────
bot       = create_bot()
dp        = create_dispatcher(bot)
scheduler = create_scheduler(bot)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── Startup ──────────────────────────────────────────────────
    logger.info("Starting Storymaker…")

    # Дополнительно создаём MEDIA_DIR из конфига (может быть изменён в .env)
    Path(settings.MEDIA_DIR).mkdir(parents=True, exist_ok=True)

    # Инициализация БД (создаёт таблицы если не существуют)
    await init_db()
    logger.info("Database initialized: %s", settings.DATABASE_URL)

    # Передаём бота в payment-роутер (нужен для create_invoice_link)
    set_bot(bot)

    # Запускаем APScheduler
    scheduler.start()
    logger.info("Scheduler started (interval=%ds)", settings.SCHEDULER_INTERVAL_SECONDS)

    if settings.use_webhook:
        await bot.set_webhook(
            url=settings.webhook_url,
            allowed_updates=dp.resolve_used_update_types(),
            drop_pending_updates=True,
            secret_token=settings.WEBHOOK_SECRET if hasattr(settings, "WEBHOOK_SECRET") else None,
        )
        logger.info("Webhook set: %s", settings.webhook_url)
    else:
        # Polling (локальная разработка / PaaS без публичного домена)
        asyncio.create_task(dp.start_polling(bot, handle_signals=False))
        logger.info("Polling started")

    yield

    # ── Shutdown ─────────────────────────────────────────────────
    logger.info("Shutting down…")
    scheduler.shutdown(wait=False)
    if settings.use_webhook:
        await bot.delete_webhook(drop_pending_updates=False)
    await bot.session.close()
    logger.info("Shutdown complete")


# ── FastAPI приложение ────────────────────────────────────────────────────
app = FastAPI(
    title="Storymaker API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",   # Убрать в продакшне: docs_url=None
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],        # В продакшне: ["https://your-domain.com"]
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── API роутеры ───────────────────────────────────────────────────────────
app.include_router(user_router)
app.include_router(payment_router)
app.include_router(admin_router)

# ── Webhook endpoint ──────────────────────────────────────────────────────
# Регистрируем только если включён webhook-режим.
# Используем стандартный Request из FastAPI, а не aiogram-aiohttp-хелпер,
# потому что мы запускаем uvicorn, а не aiohttp.
if settings.use_webhook:
    from aiogram.types import Update

    @app.post(settings.WEBHOOK_PATH)
    async def telegram_webhook(request: Request):
        body = await request.body()
        # model_validate_json — правильный путь в pydantic v2 / aiogram 3.x
        update = Update.model_validate_json(body)
        await dp.feed_update(bot, update)
        return {"ok": True}

# ── Статика: Mini App и Admin Panel ──────────────────────────────────────
# Монтируем после роутеров, чтобы API-пути имели приоритет
if os.path.isdir("static/app"):
    app.mount("/app", StaticFiles(directory="static/app", html=True), name="miniapp")
if os.path.isdir("static/admin"):
    app.mount("/admin", StaticFiles(directory="static/admin", html=True), name="admin")

# ── Health check ──────────────────────────────────────────────────────────
@app.get("/health", tags=["system"])
async def health():
    return {"status": "ok", "version": "1.0.0"}


# ── Запуск ────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    port = int(os.environ.get("PORT", os.environ.get("APP_PORT", 8080)))
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        loop="asyncio",
        access_log=True,
        reload=False,
    )
