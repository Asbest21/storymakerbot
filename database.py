# database.py
# SQLAlchemy 2.x async engine, Base, session factory.
# Совместимо с: sqlalchemy==2.0.x, aiosqlite==0.20.x, Python 3.11+
#
# ВАЖНО: connect_args={"check_same_thread": False} нужен ТОЛЬКО для sqlite.
# При смене на PostgreSQL — убрать этот параметр.

from __future__ import annotations
import enum
from datetime import datetime, timezone
from collections.abc import AsyncGenerator          # typing.AsyncGenerator deprecated в 3.13

from sqlalchemy import (
    Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, func,
)
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,                                     # новый миксин SQLAlchemy 2.0
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from config import settings

# ── Engine & Session ─────────────────────────────────────────────────────────
# NullPool обязателен для SQLite + async чтобы избежать "Cannot operate on closed database"
from sqlalchemy.pool import NullPool

engine = create_async_engine(
    settings.DATABASE_URL,
    echo=False,
    # NullPool нужен только для SQLite (aiosqlite не поддерживает пул соединений)
    poolclass=NullPool if "sqlite" in settings.DATABASE_URL else None,
    connect_args={"check_same_thread": False} if "sqlite" in settings.DATABASE_URL else {},
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI/aiogram dependency: сессия БД."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Создать все таблицы при первом запуске."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


# ── Base ─────────────────────────────────────────────────────────────────────
# AsyncAttrs — миксин SQLAlchemy 2.0+, нужен для корректной ленивой загрузки
# в async-контексте. DeclarativeBase — единственный базовый класс в SA 2.x.
class Base(AsyncAttrs, DeclarativeBase):
    pass


def utcnow() -> datetime:
    # datetime.utcnow() deprecated в Python 3.12 — используем timezone.utc
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ── Enums ─────────────────────────────────────────────────────────────────────
class Plan(str, enum.Enum):
    free  = "free"
    start = "start"
    pro   = "pro"


class StoryStatus(str, enum.Enum):
    pending   = "pending"
    posted    = "posted"
    failed    = "failed"
    cancelled = "cancelled"


class PaymentStatus(str, enum.Enum):
    pending   = "pending"
    completed = "completed"
    refunded  = "refunded"


# ── Models ────────────────────────────────────────────────────────────────────
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # telegram_user_id
    username: Mapped[str | None] = mapped_column(String(64))
    full_name: Mapped[str] = mapped_column(String(256), nullable=False)
    plan: Mapped[Plan] = mapped_column(
        Enum(Plan), nullable=False, default=Plan.free, server_default="free"
    )
    plan_expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    stories_used: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow, server_default=func.now())

    connections: Mapped[list["BusinessConnection"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    stories: Mapped[list["ScheduledStory"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class BusinessConnection(Base):
    __tablename__ = "business_connections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    business_connection_id: Mapped[str] = mapped_column(String(256), nullable=False, unique=True, index=True)
    can_post_stories: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    can_delete_stories: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    connected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="connections")


class ScheduledStory(Base):
    __tablename__ = "scheduled_stories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    business_connection_id: Mapped[str] = mapped_column(String(256), nullable=False, index=True)
    media_type: Mapped[str] = mapped_column(String(10), nullable=False)       # photo | video
    media_file_id: Mapped[str | None] = mapped_column(String(512))             # Telegram file_id
    media_local_path: Mapped[str | None] = mapped_column(String(512))          # путь до публикации
    caption: Mapped[str | None] = mapped_column(String(200))
    link_url: Mapped[str | None] = mapped_column(String(2048))
    link_text: Mapped[str | None] = mapped_column(String(64))
    protect_content: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    status: Mapped[StoryStatus] = mapped_column(
        Enum(StoryStatus), nullable=False, default=StoryStatus.pending, index=True
    )
    telegram_story_id: Mapped[int | None] = mapped_column(Integer)
    error_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="stories")


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    plan: Mapped[Plan] = mapped_column(Enum(Plan), nullable=False)
    stars_amount: Mapped[int] = mapped_column(Integer, nullable=False)
    telegram_payment_charge_id: Mapped[str] = mapped_column(String(256), nullable=False, unique=True, index=True)
    invoice_payload: Mapped[str] = mapped_column(String(256), nullable=False)
    status: Mapped[PaymentStatus] = mapped_column(
        Enum(PaymentStatus), nullable=False, default=PaymentStatus.pending
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())

    user: Mapped["User"] = relationship(back_populates="payments")


class Promocode(Base):
    __tablename__ = "promocodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    plan: Mapped[Plan] = mapped_column(Enum(Plan), nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())

    usages: Mapped[list["PromoUsage"]] = relationship(back_populates="promocode", cascade="all, delete-orphan")


class PromoUsage(Base):
    __tablename__ = "promo_usages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    promocode_id: Mapped[int] = mapped_column(Integer, ForeignKey("promocodes.id"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    used_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, server_default=func.now())

    promocode: Mapped["Promocode"] = relationship(back_populates="usages")
