import hashlib
import hmac
import time
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qsl

import jwt
from fastapi import HTTPException, status
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from backend.models import User
from backend.modules.auth.schemas import TelegramUser


def validate_telegram_data(init_data: str) -> TelegramUser:
    """Проверяет подпись и срок действия Telegram initData"""
    bot_token = settings.bot_token.get_secret_value()

    if not bot_token:
        raise HTTPException(status_code=503, detail="Telegram-авторизация не настроена")

    try:
        pairs = parse_qsl(
            init_data,
            keep_blank_values=True,
            strict_parsing=True,
            max_num_fields=64,
            errors="strict",
        )
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("Повторяющиеся параметры")
        received_hash = data.pop("hash")
        check_string = "\n".join(
            f"{key}={value}" for key, value in sorted(data.items())
        )
        secret_key = hmac.new(
            b"WebAppData", bot_token.encode(), hashlib.sha256
        ).digest()
        expected_hash = hmac.new(
            secret_key, check_string.encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(
            expected_hash.encode(),
            received_hash.encode(),
        ):
            raise ValueError("Неверная подпись")
        auth_date = int(data["auth_date"])
        age = int(time.time()) - auth_date
        if age < -30 or age > settings.telegram_auth_max_age:
            raise ValueError("Недопустимое время авторизации")
        return TelegramUser.model_validate_json(data["user"])
    except (ValueError, KeyError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительные данные Telegram",
        ) from error


def get_jwt_secret() -> str:
    """Возвращает настроенный секрет JWT"""
    secret = settings.jwt_secret.get_secret_value()

    if len(secret) < 32:
        raise HTTPException(status_code=503, detail="JWT-авторизация не настроена")
    return secret


def create_access_token(user_id: int) -> str:
    """Создает токен доступа пользователя"""
    now = datetime.now(UTC)

    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm="HS256")


def decode_access_token(token: str) -> int:
    """Проверяет JWT и возвращает идентификатор пользователя"""
    try:
        payload = jwt.decode(
            token,
            get_jwt_secret(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp", "iat"]},
        )
        user_id = int(payload["sub"])
        if not 0 < user_id < 2**63:
            raise ValueError("Недопустимый идентификатор")
        return user_id
    except (jwt.InvalidTokenError, ValueError, TypeError) as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный или просроченный токен",
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


async def register_telegram_user(
    session: AsyncSession, telegram_user: TelegramUser
) -> User:
    """Создает пользователя или обновляет его данные Telegram"""
    statement = insert(User).values(
        telegram_id=telegram_user.id,
        name=telegram_user.first_name,
        username=telegram_user.username,
    )

    upsert = statement.on_conflict_do_update(
        index_elements=[User.telegram_id],
        set_={"name": statement.excluded.name, "username": statement.excluded.username},
    ).returning(User)

    result = await session.execute(upsert)
    user = result.scalar_one()
    await session.commit()
    return user
