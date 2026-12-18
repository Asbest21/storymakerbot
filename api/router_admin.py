# api/router_admin.py
# Эндпоинты для веб-панели администратора.
# Все маршруты защищены require_admin (проверка ADMIN_IDS через initData).
#
#   GET  /api/admin/stats
#   GET  /api/admin/users
#   GET  /api/admin/stories
#   POST /api/admin/promos
#   DELETE /api/admin/promos/{id}
#   POST /api/admin/users/{id}/plan

from __future__ import annotations
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
from datetime import timedelta

from api.deps import get_db, require_admin
from database import (
    Payment, PaymentStatus, Plan, Promocode, ScheduledStory, StoryStatus, User, utcnow,
)
from config import settings

router = APIRouter(prefix="/api/admin", tags=["admin"])


@router.get("/stats")
async def admin_stats(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    total_users = (await db.execute(select(func.count(User.id)))).scalar()
    plan_counts = {}
    for plan in Plan:
        c = (await db.execute(select(func.count(User.id)).where(User.plan == plan))).scalar()
        plan_counts[plan.value] = c

    total_stars = (await db.execute(
        select(func.coalesce(func.sum(Payment.stars_amount), 0))
        .where(Payment.status == PaymentStatus.completed)
    )).scalar()

    pending  = (await db.execute(select(func.count(ScheduledStory.id)).where(ScheduledStory.status == StoryStatus.pending))).scalar()
    posted   = (await db.execute(select(func.count(ScheduledStory.id)).where(ScheduledStory.status == StoryStatus.posted))).scalar()
    failed   = (await db.execute(select(func.count(ScheduledStory.id)).where(ScheduledStory.status == StoryStatus.failed))).scalar()

    return {
        "users": {"total": total_users, **plan_counts},
        "stars_earned": total_stars,
        "stories": {"pending": pending, "posted": posted, "failed": failed},
    }


@router.get("/users")
async def admin_users(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    limit: int = 50, offset: int = 0,
    plan: Optional[str] = None,
):
    stmt = select(User).order_by(User.created_at.desc()).limit(limit).offset(offset)
    if plan:
        stmt = stmt.where(User.plan == Plan(plan))
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": u.id, "username": u.username, "full_name": u.full_name,
            "plan": u.plan.value, "stories_used": u.stories_used,
            "plan_expires_at": u.plan_expires_at.isoformat() if u.plan_expires_at else None,
            "created_at": u.created_at.isoformat(),
        }
        for u in rows
    ]


@router.get("/stories")
async def admin_stories(
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
    status_filter: Optional[str] = None,
    limit: int = 50, offset: int = 0,
):
    stmt = select(ScheduledStory).order_by(ScheduledStory.scheduled_at.desc()).limit(limit).offset(offset)
    if status_filter:
        stmt = stmt.where(ScheduledStory.status == StoryStatus(status_filter))
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": s.id, "user_id": s.user_id,
            "bc_id": s.business_connection_id,
            "media_type": s.media_type,
            "scheduled_at": s.scheduled_at.isoformat(),
            "status": s.status.value,
            "error_text": s.error_text,
        }
        for s in rows
    ]


class PromoCreate(BaseModel):
    code: str
    plan: str
    max_uses: int = 0
    expires_days: Optional[int] = None


@router.post("/promos", status_code=201)
async def create_promo(
    body: PromoCreate,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    code = body.code.strip().upper()
    existing = (await db.execute(select(Promocode).where(Promocode.code == code))).scalar_one_or_none()
    if existing:
        raise HTTPException(status_code=409, detail="Промокод уже существует")

    promo = Promocode(
        code=code,
        plan=Plan(body.plan),
        max_uses=body.max_uses,
        expires_at=utcnow() + timedelta(days=body.expires_days) if body.expires_days else None,
        created_by=admin.id,
    )
    db.add(promo)
    await db.flush()
    return {"id": promo.id, "code": promo.code, "plan": promo.plan.value}


@router.delete("/promos/{promo_id}", status_code=204)
async def delete_promo(
    promo_id: int,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    promo = await db.get(Promocode, promo_id)
    if not promo:
        raise HTTPException(status_code=404, detail="Промокод не найден")
    await db.delete(promo)


class PlanUpdate(BaseModel):
    plan: str
    days: int = 30


@router.post("/users/{user_id}/plan")
async def set_user_plan(
    user_id: int,
    body: PlanUpdate,
    _: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
):
    user = await db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    user.plan = Plan(body.plan)
    user.plan_expires_at = utcnow() + timedelta(days=body.days)
    user.stories_used = 0
    return {"ok": True, "plan": user.plan.value}
