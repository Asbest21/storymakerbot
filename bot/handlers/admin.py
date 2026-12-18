# bot/handlers/admin.py
# Telegram-команды для администраторов (ADMIN_IDS).
# /stats, /broadcast, /addpromo, /users

from __future__ import annotations
import logging
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import Payment, PaymentStatus, Plan, ScheduledStory, StoryStatus, User

logger = logging.getLogger(__name__)
router = Router(name="admin")

# Фильтр: только из ADMIN_IDS
def is_admin(message: Message) -> bool:
    return message.from_user.id in settings.ADMIN_IDS

router.message.filter(F.from_user.func(lambda u: u.id in settings.ADMIN_IDS))


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: AsyncSession) -> None:
    total_users  = (await db.execute(select(func.count(User.id)))).scalar()
    free_users   = (await db.execute(select(func.count(User.id)).where(User.plan == Plan.free))).scalar()
    start_users  = (await db.execute(select(func.count(User.id)).where(User.plan == Plan.start))).scalar()
    pro_users    = (await db.execute(select(func.count(User.id)).where(User.plan == Plan.pro))).scalar()
    total_stars  = (await db.execute(
        select(func.coalesce(func.sum(Payment.stars_amount), 0))
        .where(Payment.status == PaymentStatus.completed)
    )).scalar()
    pending_stories = (await db.execute(
        select(func.count(ScheduledStory.id))
        .where(ScheduledStory.status == StoryStatus.pending)
    )).scalar()
    posted_stories = (await db.execute(
        select(func.count(ScheduledStory.id))
        .where(ScheduledStory.status == StoryStatus.posted)
    )).scalar()

    await message.answer(
        "<b>📊 Статистика Сторимейкер</b>\n\n"
        f"👥 Пользователей: <b>{total_users}</b>\n"
        f"  🆓 Бесплатно: {free_users}\n"
        f"  🚀 Старт:     {start_users}\n"
        f"  ⚡ Про:        {pro_users}\n\n"
        f"⭐ Stars заработано: <b>{total_stars}</b>\n\n"
        f"📅 Историй в очереди: <b>{pending_stories}</b>\n"
        f"✅ Опубликовано:      <b>{posted_stories}</b>"
    )


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, db: AsyncSession) -> None:
    text = message.text.removeprefix("/broadcast").strip()
    if not text:
        await message.answer("Использование: /broadcast <текст сообщения>")
        return

    users_q = await db.execute(select(User.id))
    user_ids = [row[0] for row in users_q.fetchall()]
    bot = message.bot
    sent = failed = 0

    for uid in user_ids:
        try:
            await bot.send_message(uid, text)
            sent += 1
        except Exception:
            failed += 1

    await message.answer(f"✅ Рассылка завершена.\nОтправлено: {sent}, ошибок: {failed}")
