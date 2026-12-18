# api/deps.py
# FastAPI dependencies:
#   • verify_init_data()     — проверка подлинности Telegram WebApp initData
#   • get_current_user()     — получение пользователя из БД по initData
#   • require_admin()        — только для ADMIN_IDS
#   • get_db()               — реэкспорт из database.py

from __future__ import annotations
import hashlib
import hmac
import json
import logging
from urllib.parse import parse_qsl, unquote

from fastapi import Depends, HTTPException, Header, status
from sqlalchemy.ext.asyncio import AsyncSession

from config import settings
from database import AsyncSessionLocal, User, get_db

logger = logging.getLogger(__name__)


async def verify_init_data(x_init_data: str = Header(...)) -> dict:
    """
    Проверяет заголовок X-Init-Data (Telegram WebApp initData).
    https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app

    Возвращает распарсенный словарь initData.
    """
    raw = unquote(x_init_data)
    params = dict(parse_qsl(raw, keep_blank_values=True))

    received_hash = params.pop("hash", None)
    if not received_hash:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="hash missing")

    # Собираем data-check-string: отсортированные пары key=value
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))

    # HMAC-SHA256: secret_key = HMAC(key="WebAppData", data=BOT_TOKEN)
    secret_key = hmac.new(b"WebAppData", settings.BOT_TOKEN.encode(), hashlib.sha256).digest()
    computed   = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(computed, received_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid initData signature")

    # Парсим user JSON
    if "user" in params:
        try:
            params["user"] = json.loads(params["user"])
        except json.JSONDecodeError:
            pass

    return params


async def get_current_user(
    init_data: dict = Depends(verify_init_data),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Возвращает User из БД, создаёт запись если нет."""
    user_data = init_data.get("user", {})
    user_id = int(user_data.get("id", 0))
    if not user_id:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="user_id not found in initData")

    user = await db.get(User, user_id)
    if user is None:
        user = User(
            id=user_id,
            username=user_data.get("username"),
            full_name=f"{user_data.get('first_name','')} {user_data.get('last_name','')}".strip(),
        )
        db.add(user)
        await db.flush()
    return user


async def require_admin(
    current_user: User = Depends(get_current_user),
) -> User:
    """Разрешает доступ только администраторам."""
    if current_user.id not in settings.ADMIN_IDS:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin access required")
    return current_user
