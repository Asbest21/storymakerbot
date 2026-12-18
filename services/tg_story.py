# services/tg_story.py
# Обёртка над Telegram Bot API для загрузки медиа и публикации Story.
#
# Telegram Business Bot API метод: postStory
# https://core.telegram.org/bots/api#poststory
#
# Параметры postStory:
#   business_connection_id  – ID бизнес-соединения
#   content                 – InputStoryContentPhoto | InputStoryContentVideo
#   active_period           – Время показа истории (6/12/24/48 часов в секундах)
#   caption                 – Подпись (до 200 символов)
#   areas                   – Список StoryArea (ссылки, стикеры и т.д.)
#   protect_content         – Защита от пересылки

from __future__ import annotations
import logging
import mimetypes
from pathlib import Path

from aiogram import Bot
from aiogram.types import (
    FSInputFile,
    InputStoryContentPhoto,
    InputStoryContentVideo,
    StoryAreaPosition,
    StoryAreaTypeLink,
    StoryArea,
)

from database import ScheduledStory

logger = logging.getLogger(__name__)

# Время жизни истории: по умолчанию 86400 секунд = 24 часа
DEFAULT_ACTIVE_PERIOD = 86_400


async def post_story_to_telegram(bot: Bot, story: ScheduledStory) -> int:
    """
    Публикует Story через Telegram Bot API (postStory).
    Возвращает story_id из ответа Telegram.
    """
    bc_id = story.business_connection_id

    # ── Определяем контент ────────────────────────────────────────
    if story.media_file_id:
        # Уже загружен ранее — используем file_id
        content = _make_content_from_file_id(story)
    elif story.media_local_path:
        # Нужно отправить локальный файл
        content = _make_content_from_local(story)
    else:
        raise ValueError(f"Story {story.id}: нет ни file_id, ни local_path")

    # ── Области (ссылка) ──────────────────────────────────────────
    areas: list[StoryArea] = []
    if story.link_url:
        areas.append(
            StoryArea(
                position=StoryAreaPosition(
                    x_percentage=5.0,
                    y_percentage=85.0,
                    width_percentage=90.0,
                    height_percentage=8.0,
                    rotation_angle=0.0,
                    corner_radius_percentage=5.0,
                ),
                type=StoryAreaTypeLink(url=story.link_url),
            )
        )

    # ── Вызов API ─────────────────────────────────────────────────
    kwargs: dict = dict(
        business_connection_id=bc_id,
        content=content,
        active_period=DEFAULT_ACTIVE_PERIOD,
        protect_content=story.protect_content,
    )
    if story.caption:
        kwargs["caption"] = story.caption[:200]
    if areas:
        kwargs["areas"] = areas

    result = await bot.post_story(**kwargs)
    # result: Story object; story.id — идентификатор
    return result.id


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_content_from_file_id(story: ScheduledStory):
    if story.media_type == "photo":
        return InputStoryContentPhoto(photo=story.media_file_id)
    elif story.media_type == "video":
        return InputStoryContentVideo(video=story.media_file_id)
    raise ValueError(f"Unknown media_type: {story.media_type}")


def _make_content_from_local(story: ScheduledStory):
    path = Path(story.media_local_path)
    if not path.exists():
        raise FileNotFoundError(f"Media file not found: {path}")

    file_input = FSInputFile(path=str(path), filename=path.name)
    if story.media_type == "photo":
        return InputStoryContentPhoto(photo=file_input)
    elif story.media_type == "video":
        return InputStoryContentVideo(video=file_input)
    raise ValueError(f"Unknown media_type: {story.media_type}")
