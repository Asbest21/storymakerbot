# scheduler.py
# APScheduler: каждые N секунд проверяет scheduled_stories,
# у которых scheduled_at <= now() и status = 'pending',
# и публикует Story через Telegram Bot API (postStory).

from __future__ import annotations
import asyncio
import logging
import os
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import AsyncSessionLocal, BusinessConnection, ScheduledStory, StoryStatus, utcnow
from services.tg_story import post_story_to_telegram

logger = logging.getLogger(__name__)


def create_scheduler(bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        check_and_publish_stories,
        trigger="interval",
        seconds=settings.SCHEDULER_INTERVAL_SECONDS,
        args=[bot],
        id="publish_stories",
        replace_existing=True,
        max_instances=1,          # Не запускать параллельно
    )
    return scheduler


async def check_and_publish_stories(bot) -> None:
    """
    Основная задача планировщика.
    Выбирает все истории с status=pending и scheduled_at <= UTC now,
    у которых бизнес-соединение активно и can_post_stories=True,
    и пытается опубликовать их.
    """
    now = utcnow()

    async with AsyncSessionLocal() as db:
        stmt = (
            select(ScheduledStory)
            .where(
                ScheduledStory.status == StoryStatus.pending,
                ScheduledStory.scheduled_at <= now,
            )
            .order_by(ScheduledStory.scheduled_at)
            .limit(20)             # Пакет за один проход
        )
        result = await db.execute(stmt)
        stories: list[ScheduledStory] = list(result.scalars().all())

        if not stories:
            return

        logger.info("Scheduler: found %d stories to publish", len(stories))

        for story in stories:
            await _publish_one(db, bot, story)

        await db.commit()


async def _publish_one(db: AsyncSession, bot, story: ScheduledStory) -> None:
    """Публикует одну историю и обновляет её статус."""
    bc_id = story.business_connection_id

    # Проверяем, что соединение активно и есть права
    bc_stmt = select(BusinessConnection).where(
        BusinessConnection.business_connection_id == bc_id,
        BusinessConnection.is_enabled == True,
        BusinessConnection.can_post_stories == True,
    )
    bc_result = await db.execute(bc_stmt)
    bc = bc_result.scalar_one_or_none()

    if bc is None:
        story.status = StoryStatus.failed
        story.error_text = "Бизнес-соединение неактивно или нет прав на публикацию Stories"
        logger.warning("Story %d: no active BC for bc_id=%s", story.id, bc_id)
        return

    try:
        tg_story_id = await post_story_to_telegram(bot, story)
        story.status           = StoryStatus.posted
        story.telegram_story_id = tg_story_id
        logger.info("Story %d published, tg_story_id=%s", story.id, tg_story_id)
    except Exception as e:
        story.status     = StoryStatus.failed
        story.error_text = str(e)[:500]
        logger.error("Story %d failed: %s", story.id, e, exc_info=True)
    finally:
        # Удаляем временный локальный файл, если он остался
        if story.media_local_path and os.path.exists(story.media_local_path):
            try:
                os.remove(story.media_local_path)
            except OSError:
                pass
        story.media_local_path = None
