# bot/handlers/payments.py
# Обработка Telegram Stars платежей:
#   • pre_checkout_query  — подтверждение оплаты
#   • successful_payment  — зачисление тарифа пользователю

from __future__ import annotations
import logging
from datetime import timedelta
from aiogram import Router, F
from aiogram.types import Message, PreCheckoutQuery
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from config import settings
from database import Payment, PaymentStatus, Plan, User, utcnow

logger = logging.getLogger(__name__)
router = Router(name="payments")

# Маппинг тарифов
PLAN_MAP: dict[str, tuple[Plan, int, int]] = {
    # payload_prefix → (Plan, stars, limit)
    "start": (Plan.start, settings.PLAN_START_PRICE, settings.PLAN_START_LIMIT),
    "pro":   (Plan.pro,   settings.PLAN_PRO_PRICE,   settings.PLAN_PRO_LIMIT),
}


@router.pre_checkout_query()
async def handle_pre_checkout(query: PreCheckoutQuery, db: AsyncSession) -> None:
    """
    Telegram требует ответить в течение 10 секунд.
    Проверяем payload и подтверждаем платёж.
    """
    payload = query.invoice_payload  # формат: "plan:{plan_name}:{user_id}"
    parts = payload.split(":")

    if len(parts) != 3 or parts[0] != "plan" or parts[1] not in PLAN_MAP:
        await query.answer(ok=False, error_message="Неверный payload платежа.")
        return

    plan_key = parts[1]
    expected_stars = PLAN_MAP[plan_key][1]

    if query.total_amount != expected_stars:
        await query.answer(ok=False, error_message="Сумма платежа не соответствует тарифу.")
        return

    await query.answer(ok=True)
    logger.info("PreCheckout approved: user=%d payload=%s", query.from_user.id, payload)


@router.message(F.successful_payment)
async def handle_successful_payment(message: Message, db: AsyncSession) -> None:
    """
    Платёж подтверждён Telegram — активируем тариф пользователя.
    """
    sp = message.successful_payment
    payload = sp.invoice_payload  # "plan:{plan_name}:{user_id}"
    parts = payload.split(":")

    if len(parts) != 3 or parts[1] not in PLAN_MAP:
        logger.error("Unknown payload in successful_payment: %s", payload)
        return

    plan_key   = parts[1]
    user_id    = message.from_user.id
    plan_enum, stars, _ = PLAN_MAP[plan_key]

    # Запись платежа
    charge_id = sp.telegram_payment_charge_id
    # Идемпотентность: избегаем дублей
    existing = await db.execute(
        select(Payment).where(Payment.telegram_payment_charge_id == charge_id)
    )
    if existing.scalar_one_or_none():
        logger.warning("Duplicate successful_payment charge_id=%s", charge_id)
        return

    payment = Payment(
        user_id=user_id,
        plan=plan_enum,
        stars_amount=stars,
        telegram_payment_charge_id=charge_id,
        invoice_payload=payload,
        status=PaymentStatus.completed,
    )
    db.add(payment)

    # Активация тарифа
    user = await db.get(User, user_id)
    if user:
        user.plan = plan_enum
        user.plan_expires_at = utcnow() + timedelta(days=settings.PLAN_DURATION_DAYS)
        user.stories_used = 0  # Сбрасываем счётчик при апгрейде

    await db.flush()

    plan_names = {"start": "Старт 🚀", "pro": "Про ⚡"}
    await message.answer(
        f"✅ <b>Оплата прошла успешно!</b>\n\n"
        f"Тариф <b>{plan_names.get(plan_key, plan_key)}</b> активирован на 30 дней.\n"
        f"⭐ Списано: <b>{stars} Stars</b>\n\n"
        "Теперь планируйте больше историй в мини-приложении!"
    )
    logger.info("Payment completed: user=%d plan=%s charge=%s", user_id, plan_key, charge_id)
