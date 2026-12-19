import hmac
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from backend.core.config import settings
from backend.core.database import get_session
from backend.models import User
from backend.modules.auth.service import decode_access_token
from backend.modules.users.service import get_user_by_id

security = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]

CredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Depends(security)]


async def get_current_user(session: SessionDep, credentials: CredentialsDep) -> User:
    """Получает авторизованного пользователя"""
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = decode_access_token(credentials.credentials)
    user = await get_user_by_id(session, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не найден",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def verify_bot_secret(
    bot_secret: Annotated[str | None, Header(alias="X-Bot-Secret")] = None,
) -> None:
    """Проверяет секретный ключ Telegram-бота"""

    expected_secret = settings.bot_api_secret.get_secret_value()
    if len(expected_secret) < 32:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Авторизация бота не настроена",
        )
    if bot_secret is None or not hmac.compare_digest(
        bot_secret.encode(), expected_secret.encode()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный ключ бота",
        )
