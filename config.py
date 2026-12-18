# config.py
# Настройки приложения через pydantic-settings.
# Все значения читаются из .env или переменных окружения.

from __future__ import annotations
from functools import lru_cache
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Telegram ──────────────────────────────────────────────────
    BOT_TOKEN: str                      # Токен бота от @BotFather
    WEBHOOK_HOST: str = ""              # https://your-domain.com
    WEBHOOK_PATH: str = "/webhook"      # Путь вебхука
    # Если пусто — polling (для локальной разработки)

    # ── Администраторы ────────────────────────────────────────────
    ADMIN_IDS: list[int] = [6226081631]           # telegram_user_id администраторов
    ADMIN_SECRET: str = "https://storymaker.bothost.tech"              # Bearer-токен для /api/admin/* (опционально)

    # ── База данных ───────────────────────────────────────────────
    DATABASE_URL: str = "sqlite+aiosqlite:///./data/storymaker.db"

    # ── Тарифы и Star-цены ───────────────────────────────────────
    PLAN_FREE_LIMIT: int = 5            # Историй в месяц на бесплатном тарифе
    PLAN_START_LIMIT: int = 30
    PLAN_START_PRICE: int = 150         # Stars (XTR)
    PLAN_PRO_LIMIT: int = 0             # 0 = безлимит
    PLAN_PRO_PRICE: int = 400           # Stars (XTR)
    PLAN_DURATION_DAYS: int = 30        # Срок действия тарифа в днях

    # ── FastAPI / Mini App ────────────────────────────────────────
    APP_HOST: str = "0.0.0.0"
    APP_PORT: int = 3000

    APP_URL: str = ""                   # Публичный URL Mini App

    # ── Медиафайлы ────────────────────────────────────────────────
    MEDIA_DIR: str = "static/media"     # Локальная директория хранения
    MAX_MEDIA_MB: int = 50              # Максимальный размер загружаемого файла

    # ── APScheduler ───────────────────────────────────────────────
    SCHEDULER_INTERVAL_SECONDS: int = 60  # Интервал проверки очереди

    @field_validator("ADMIN_IDS", mode="before")
    @classmethod
    def parse_admin_ids(cls, v: object) -> list[int]:
        """Принимает '123,456' или [123, 456] — pydantic v2 совместимо."""
        if isinstance(v, str):
            return [int(x.strip()) for x in v.split(",") if x.strip()]
        if isinstance(v, (list, tuple)):
            return [int(x) for x in v]
        return []

    @property
    def webhook_url(self) -> str:
        return f"{self.WEBHOOK_HOST}{self.WEBHOOK_PATH}"

    @property
    def use_webhook(self) -> bool:
        return bool(self.WEBHOOK_HOST)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
