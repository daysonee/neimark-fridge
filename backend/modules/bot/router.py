from fastapi import APIRouter, Depends, Query, Response, status

from backend.core.dependencies import SessionDep, verify_bot_secret
from backend.modules.auth.schemas import AuthResponse, TelegramUser
from backend.modules.auth.service import (
    create_access_token,
    get_jwt_secret,
    register_telegram_user,
)
from backend.modules.notifications.delivery import (
    claim_notifications,
    confirm_notification,
)
from backend.modules.notifications.schemas import (
    NotificationConfirm,
    NotificationDelivery,
)
from backend.modules.notifications.service import check_expiring_products
from backend.modules.users.schemas import UserRead

router = APIRouter(
    prefix="/bot",
    tags=["Bot"],
    dependencies=[Depends(verify_bot_secret)],
)


@router.post("/auth")
async def bot_auth(
    data: TelegramUser,
    session: SessionDep,
    response: Response,
) -> AuthResponse:
    """Авторизует пользователя через Telegram-бота"""

    get_jwt_secret()
    user = await register_telegram_user(session, data)
    response.headers["Cache-Control"] = "no-store"

    return AuthResponse(
        access_token=create_access_token(user.id),
        user=UserRead.model_validate(user),
    )


@router.post("/notifications/claim")
async def get_notifications(
    session: SessionDep,
    response: Response,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[NotificationDelivery]:
    """Получает уведомления для отправки пользователям"""

    response.headers["Cache-Control"] = "no-store"

    return await claim_notifications(session, limit)


@router.post(
    "/notifications/{notification_id}/confirm", status_code=status.HTTP_204_NO_CONTENT
)
async def confirm_delivery(
    notification_id: int,
    data: NotificationConfirm,
    session: SessionDep,
) -> None:
    """Подтверждает доставку уведомления пользователю"""

    await confirm_notification(
        session,
        notification_id,
        data.delivery_token,
    )


@router.post("/notifications/check-expiry", status_code=status.HTTP_204_NO_CONTENT)
async def check_expiry(session: SessionDep) -> None:
    """Запускает проверку сроков годности продуктов"""

    await check_expiring_products(session)
