# bot/handlers/start.py
# /start, /help, главное меню с кнопкой открытия Mini App.

from __future__ import annotations
from aiogram import Router, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (
    Message,
    CallbackQuery,
    WebAppInfo,
    LabeledPrice,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import User, Plan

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
            web_app=WebAppInfo(url=f"{settings.APP_URL.rstrip('/')}/app/"),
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
        f"🚀 Старт — {settings.PLAN_START_PRICE} ⭐ Stars / {settings.PLAN_START_LIMIT} историй в месяц\n"
        f"⚡ Про — {settings.PLAN_PRO_PRICE} ⭐ Stars / безлимит в месяц"
    )


@router.callback_query(F.data == "my_plan")
async def cb_my_plan(callback: CallbackQuery, db: AsyncSession) -> None:
    user = await db.get(User, callback.from_user.id)
    if not user:
        await callback.answer("Нажмите /start для регистрации.", show_alert=True)
        return

    limits = {
        Plan.free: 5,
        Plan.start: settings.PLAN_START_LIMIT,
        Plan.pro: "безлимит",
    }
    limit_val = limits.get(user.plan, 5)
    expires = (
        user.plan_expires_at.strftime("%d.%m.%Y %H:%M UTC")
        if user.plan_expires_at
        else "бессрочно"
    )

    builder = InlineKeyboardBuilder()
    builder.button(text="💫 Улучшить тариф", callback_data="upgrade")

    await callback.message.answer(
        f"📊 <b>Ваш текущий тариф:</b> {_plan_badge(user.plan)}\n"
        f"📈 Использовано историй: <b>{user.stories_used}</b> / {limit_val}\n"
        f"⏳ Действует до: <b>{expires}</b>",
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data == "upgrade")
async def cb_upgrade(callback: CallbackQuery) -> None:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=f"🚀 Старт — {settings.PLAN_START_PRICE} ⭐",
        callback_data="buy:start",
    )
    builder.button(
        text=f"⚡ Про — {settings.PLAN_PRO_PRICE} ⭐",
        callback_data="buy:pro",
    )
    builder.adjust(1)

    await callback.message.answer(
        "💫 <b>Выберите тариф для оплаты через Telegram Stars:</b>\n\n"
        f"🚀 <b>Старт</b> — {settings.PLAN_START_LIMIT} историй на {settings.PLAN_DURATION_DAYS} дн.\n"
        f"⚡ <b>Про</b> — безлимит историй на {settings.PLAN_DURATION_DAYS} дн.",
        reply_markup=builder.as_markup(),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_plan(callback: CallbackQuery) -> None:
    plan_key = callback.data.split(":", 1)[1]
    plans = {
        "start": ("Тариф «Старт» 🚀", f"{settings.PLAN_START_LIMIT} историй на {settings.PLAN_DURATION_DAYS} дней", settings.PLAN_START_PRICE),
        "pro": ("Тариф «Про» ⚡", f"Безлимит историй на {settings.PLAN_DURATION_DAYS} дней", settings.PLAN_PRO_PRICE),
    }
    if plan_key not in plans:
        await callback.answer("Неизвестный тариф", show_alert=True)
        return

    title, description, price = plans[plan_key]
    await callback.message.answer_invoice(
        title=title,
        description=description,
        payload=f"plan:{plan_key}:{callback.from_user.id}",
        provider_token="",  # Для Telegram Stars всегда пустая строка
        currency="XTR",
        prices=[LabeledPrice(label=title, amount=price)],
    )
    await callback.answer()

