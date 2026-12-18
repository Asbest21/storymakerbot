# api/router_payment.py
# POST /api/payment/invoice  — создаёт Stars-инвойс через aiogram Bot
# POST /api/payment/promo    — применить промокод

from __future__ import annotations
import logging
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from datetime import timedelta

from api.deps import get_current_user, get_db
from config import settings
from database import Plan, Promocode, PromoUsage, User, utcnow

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/payment", tags=["payment"])

# Глобальная ссылка на бота (устанавливается в main.py)
_bot = None

def set_bot(bot):
    global _bot
    _bot = bot


PLANS = {
    "start": {
        "title": "🚀 Старт — 30 историй",
        "description": "30 запланированных Stories в месяц",
        "price": settings.PLAN_START_PRICE,
        "plan": Plan.start,
    },
    "pro": {
        "title": "⚡ Про — Безлимит",
        "description": "Неограниченное количество Stories в месяц",
        "price": settings.PLAN_PRO_PRICE,
        "plan": Plan.pro,
    },
}


class InvoiceRequest(BaseModel):
    plan: str  # "start" | "pro"


class PromoRequest(BaseModel):
    code: str


@router.post("/invoice")
async def create_invoice(
    body: InvoiceRequest,
    user: User = Depends(get_current_user),
):
    if body.plan not in PLANS:
        raise HTTPException(status_code=400, detail="Неизвестный тариф")
    if _bot is None:
        raise HTTPException(status_code=503, detail="Bot not initialized")

    p = PLANS[body.plan]
    payload = f"plan:{body.plan}:{user.id}"

    # Создаём Stars-инвойс и получаем ссылку для оплаты
    link = await _bot.create_invoice_link(
        title=p["title"],
        description=p["description"],
        payload=payload,
        currency="XTR",                   # Telegram Stars
        prices=[{"label": p["title"], "amount": p["price"]}],
    )
    return {"invoice_url": link, "stars": p["price"], "plan": body.plan}


@router.post("/promo")
async def apply_promo(
    body: PromoRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    code_upper = body.code.strip().upper()
    stmt = select(Promocode).where(Promocode.code == code_upper)
    promo: Promocode | None = (await db.execute(stmt)).scalar_one_or_none()

    if not promo:
        raise HTTPException(status_code=404, detail="Промокод не найден")

    now = utcnow()
    if promo.expires_at and promo.expires_at < now:
        raise HTTPException(status_code=410, detail="Промокод истёк")
    if promo.max_uses > 0 and promo.used_count >= promo.max_uses:
        raise HTTPException(status_code=410, detail="Промокод исчерпан")

    # Уже использован этим пользователем?
    used_stmt = select(PromoUsage).where(
        PromoUsage.promocode_id == promo.id,
        PromoUsage.user_id == user.id,
    )
    if (await db.execute(used_stmt)).scalar_one_or_none():
        raise HTTPException(status_code=409, detail="Промокод уже использован вами")

    # Применяем
    user.plan = promo.plan
    user.plan_expires_at = now + timedelta(days=settings.PLAN_DURATION_DAYS)
    user.stories_used = 0
    promo.used_count += 1
    db.add(PromoUsage(promocode_id=promo.id, user_id=user.id))
    await db.flush()

    return {"success": True, "plan": promo.plan.value, "expires_at": user.plan_expires_at.isoformat()}
