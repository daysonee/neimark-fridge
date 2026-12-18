from fastapi import APIRouter, Response

from backend.core.dependencies import SessionDep
from backend.modules.auth.schemas import AuthResponse, TelegramAuthRequest
from backend.modules.auth.service import (
    create_access_token,
    get_jwt_secret,
    register_telegram_user,
    validate_telegram_data,
)
from backend.modules.users.schemas import UserRead

router = APIRouter(prefix="/auth", tags=["Auth"])


@router.post("/telegram")
async def telegram_auth(
    data: TelegramAuthRequest, session: SessionDep, response: Response
) -> AuthResponse:
    """Авторизует пользователя через Telegram Mini App"""
    telegram_user = validate_telegram_data(data.init_data)
    get_jwt_secret()
    user = await register_telegram_user(session, telegram_user)
    response.headers["Cache-Control"] = "no-store"

    return AuthResponse(
        access_token=create_access_token(user.id),
        user=UserRead.model_validate(user),
    )
