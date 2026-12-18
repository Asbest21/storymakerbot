
# bot/handlers/start.py
# /start, /help, главное меню с кнопкой открытия Mini App.

from __future__ import annotations
from aiogram import Router
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import User, Plan, utcnow

router = Router(name="start")


def _plan_badge(plan: Plan) -> str:
    return {"free": "🆓 Бесплатно", "start": "🚀 Старт", "pro": "⚡ Про"}.get(plan.value, plan.value)


@router.message(CommandStart())
async def cmd_start(message: Message, db: AsyncSession) -> None:
    user_id = message.from_user.id

    # Upsert пользователя
    user = await db.get(User, user_id)
    if user is None:
        user = User(
            id=user_id,
            username=message.from_user.username,
            full_name=message.from_user.full_name,
        )
        db.add(user)
        await db.flush()
    else:
        user.username  = message.from_user.username
        user.full_name = message.from_user.full_name

    # Кнопки
    builder = InlineKeyboardBuilder()
    if settings.APP_URL:
        builder.button(
            text="🎬 Открыть Сторимейкер",
            web_app=WebAppInfo(url=f"{settings.APP_URL}/app/"),
        )
    builder.button(text="📊 Мой тариф", callback_data="my_plan")
    builder.button(text="💫 Улучшить тариф", callback_data="upgrade")
    builder.adjust(1)

    await message.answer(
        f"👋 Привет, <b>{message.from_user.first_name}</b>!\n\n"
        "🎬 <b>Сторимейкер</b> — автопланировщик Telegram Stories "
        "для вашего бизнес-аккаунта.\n\n"
        "• Создавайте и планируйте Stories заранее\n"
        "• Загружайте фото и видео\n"
        "• Добавляйте ссылки и подписи\n\n"
        "Подключите бизнес-аккаунт через настройки Telegram → "
        "<b>Telegram Business → Чат-боты</b> и выберите этого бота.",
        reply_markup=builder.as_markup(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "<b>Как пользоваться:</b>\n\n"
        "1️⃣ Подключите бизнес-аккаунт:\n"
        "   Настройки → Telegram Business → Чат-боты\n\n"
        "2️⃣ Откройте мини-приложение кнопкой ниже\n\n"
        "3️⃣ Загрузите фото/видео, задайте время публикации\n\n"
        "4️⃣ Бот опубликует Story автоматически 🎉\n\n"
        "<b>Тарифы:</b>\n"
        "🆓 Бесплатно — 5 историй\n"
        "🚀 Старт — 150 ⭐ Stars / 30 историй в месяц\n"
        "⚡ Про — 400 ⭐ Stars / безлимит в месяц"
    )
