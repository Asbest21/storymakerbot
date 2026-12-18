# bot/handlers/business.py
# Обработка BusinessConnection-событий:
#   • business_connection  — пользователь подключил/отключил бизнес-аккаунт
#   • Сохранение business_connection_id и прав в БД.

from __future__ import annotations
import logging
from aiogram import Router
from aiogram.filters import IS_BUSINESS_BOT
from aiogram.types import BusinessConnection, Message
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

from database import BusinessConnection as BusinessConnectionModel, User, utcnow

logger = logging.getLogger(__name__)
router = Router(name="business")


@router.business_connection()
async def on_business_connection(
    event: BusinessConnection,
    db: AsyncSession,
) -> None:
    """
    Вызывается когда пользователь:
    - Подключает бизнес-аккаунт к боту  (is_enabled=True)
    - Отзывает права у бота             (is_enabled=False)
    """
    user_id = event.user.id
    bc_id   = event.id
    rights  = event.rights  # BusinessBotRights | None

    logger.info(
        "BusinessConnection: user=%d bc_id=%s enabled=%s rights=%s",
        user_id, bc_id, event.is_enabled, rights,
    )

    # Убедимся, что пользователь существует в БД
    user = await db.get(User, user_id)
    if user is None:
        user = User(
            id=user_id,
            username=event.user.username,
            full_name=event.user.full_name,
        )
        db.add(user)
        await db.flush()

    # can_post_stories / can_delete_stories доступны через rights
    can_post   = bool(rights and getattr(rights, "can_post_stories", False))
    can_delete = bool(rights and getattr(rights, "can_delete_stories", False))

    # Ищем существующую запись
    existing_stmt = select(BusinessConnectionModel).where(
        BusinessConnectionModel.business_connection_id == bc_id
    )
    result = await db.execute(existing_stmt)
    bc_row = result.scalar_one_or_none()

    if bc_row is None:
        bc_row = BusinessConnectionModel(
            user_id=user_id,
            business_connection_id=bc_id,
            can_post_stories=can_post,
            can_delete_stories=can_delete,
            is_enabled=event.is_enabled,
        )
        db.add(bc_row)
    else:
        bc_row.can_post_stories  = can_post
        bc_row.can_delete_stories = can_delete
        bc_row.is_enabled        = event.is_enabled

    await db.flush()

    # Уведомляем пользователя
    try:
        bot = event.bot  # aiogram 3.x: bot доступен через event
        if event.is_enabled:
            text = (
                "✅ <b>Бизнес-аккаунт подключён!</b>\n\n"
                f"ID соединения: <code>{bc_id}</code>\n"
                f"Публикация и��торий: {'✅' if can_post else '❌'}\n\n"
                "Теперь вы можете планировать Stories через мини-приложение."
            )
        else:
            text = (
                "⚠️ <b>Бизнес-аккаунт отключён.</b>\n"
                "Запланированные истории не будут публиковаться."
            )
        await bot.send_message(user_id, text)
    except Exception as e:
        logger.warning("Failed to notify user %d: %s", user_id, e)
