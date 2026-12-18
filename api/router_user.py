# api/router_user.py
# REST API для пользователей Mini App:
#   GET  /api/me                   — профиль + тариф + лимиты
#   GET  /api/connections          — список бизнес-соединений
#   GET  /api/stories              — список историй пользователя
#   POST /api/stories              — создать запланированную историю
#   DELETE /api/stories/{id}       — отменить/удалить историю
#   POST /api/stories/upload       — загрузить медиафайл

from __future__ import annotations
import os, shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.deps import get_current_user, get_db
from config import settings
from database import (
    BusinessConnection, Plan, ScheduledStory, StoryStatus, User, utcnow,
)

router = APIRouter(prefix="/api", tags=["user"])

PLAN_LIMITS = {
    Plan.free:  settings.PLAN_FREE_LIMIT,
    Plan.start: settings.PLAN_START_LIMIT,
    Plan.pro:   0,  # 0 = безлимит
}


@router.get("/me")
async def get_me(user: User = Depends(get_current_user)):
    limit = PLAN_LIMITS[user.plan]
    return {
        "id":           user.id,
        "username":     user.username,
        "full_name":    user.full_name,
        "plan":         user.plan.value,
        "plan_expires_at": user.plan_expires_at.isoformat() if user.plan_expires_at else None,
        "stories_used": user.stories_used,
        "stories_limit": limit,
        "stories_left":  max(0, limit - user.stories_used) if limit > 0 else -1,
    }


@router.get("/connections")
async def get_connections(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    stmt = select(BusinessConnection).where(
        BusinessConnection.user_id == user.id,
        BusinessConnection.is_enabled == True,
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [
        {
            "id":                     r.id,
            "business_connection_id": r.business_connection_id,
            "can_post_stories":       r.can_post_stories,
            "can_delete_stories":     r.can_delete_stories,
            "connected_at":           r.connected_at.isoformat(),
        }
        for r in rows
    ]


@router.get("/stories")
async def get_stories(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    limit: int = 50,
    offset: int = 0,
):
    stmt = (
        select(ScheduledStory)
        .where(ScheduledStory.user_id == user.id)
        .order_by(ScheduledStory.scheduled_at.desc())
        .limit(limit).offset(offset)
    )
    result = await db.execute(stmt)
    rows = result.scalars().all()
    return [_story_dict(r) for r in rows]


@router.post("/stories", status_code=status.HTTP_201_CREATED)
async def create_story(
    business_connection_id: str = Form(...),
    media_type: str             = Form(...),  # photo | video
    scheduled_at: datetime      = Form(...),  # ISO 8601 UTC
    caption: Optional[str]      = Form(None),
    link_url: Optional[str]     = Form(None),
    link_text: Optional[str]    = Form(None),
    protect_content: bool       = Form(False),
    media_file_id: Optional[str]= Form(None),  # если уже загружен
    local_filename: Optional[str]= Form(None), # имя файла после /stories/upload
    user: User                  = Depends(get_current_user),
    db: AsyncSession            = Depends(get_db),
):
    # Проверка лимита тарифа
    limit = PLAN_LIMITS[user.plan]
    if limit > 0 and user.stories_used >= limit:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Превышен лимит тарифа ({limit} историй). Улучшите тариф.",
        )

    # Проверка прав бизнес-соединения
    bc_stmt = select(BusinessConnection).where(
        BusinessConnection.business_connection_id == business_connection_id,
        BusinessConnection.user_id == user.id,
        BusinessConnection.is_enabled == True,
        BusinessConnection.can_post_stories == True,
    )
    bc = (await db.execute(bc_stmt)).scalar_one_or_none()
    if bc is None:
        raise HTTPException(status_code=404, detail="Бизнес-соединение не найдено или нет прав.")

    # scheduled_at в прошлом?
    if scheduled_at.replace(tzinfo=None) <= utcnow():
        raise HTTPException(status_code=400, detail="scheduled_at должен быть в будущем.")

    local_path = None
    if local_filename:
        candidate = Path(settings.MEDIA_DIR) / str(user.id) / local_filename
        if candidate.exists():
            local_path = str(candidate)

    story = ScheduledStory(
        user_id=user.id,
        business_connection_id=business_connection_id,
        media_type=media_type,
        media_file_id=media_file_id,
        media_local_path=local_path,
        caption=caption,
        link_url=link_url,
        link_text=link_text,
        protect_content=protect_content,
        scheduled_at=scheduled_at.replace(tzinfo=None),
    )
    db.add(story)
    user.stories_used += 1
    await db.flush()
    return _story_dict(story)


@router.post("/stories/upload")
async def upload_media(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
):
    if file.size and file.size > settings.MAX_MEDIA_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"Файл превышает {settings.MAX_MEDIA_MB} МБ")

    ext = Path(file.filename or "file").suffix.lower()
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov"}
    if ext not in allowed:
        raise HTTPException(status_code=415, detail=f"Формат {ext} не поддерживается")

    save_dir = Path(settings.MEDIA_DIR) / str(user.id)
    save_dir.mkdir(parents=True, exist_ok=True)

    import uuid
    filename = f"{uuid.uuid4().hex}{ext}"
    dest = save_dir / filename

    with open(dest, "wb") as f:
        shutil.copyfileobj(file.file, f)

    return {"filename": filename, "size": dest.stat().st_size}


@router.delete("/stories/{story_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_story(
    story_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    story = await db.get(ScheduledStory, story_id)
    if not story or story.user_id != user.id:
        raise HTTPException(status_code=404, detail="История не найдена")
    if story.status != StoryStatus.pending:
        raise HTTPException(status_code=400, detail="Можно отменить только ожидающие истории")
    story.status = StoryStatus.cancelled
    if user.stories_used > 0:
        user.stories_used -= 1


def _story_dict(s: ScheduledStory) -> dict:
    return {
        "id":                     s.id,
        "business_connection_id": s.business_connection_id,
        "media_type":             s.media_type,
        "media_file_id":          s.media_file_id,
        "caption":                s.caption,
        "link_url":               s.link_url,
        "link_text":              s.link_text,
        "protect_content":        s.protect_content,
        "scheduled_at":           s.scheduled_at.isoformat(),
        "status":                 s.status.value,
        "telegram_story_id":      s.telegram_story_id,
        "error_text":             s.error_text,
        "created_at":             s.created_at.isoformat(),
    }
