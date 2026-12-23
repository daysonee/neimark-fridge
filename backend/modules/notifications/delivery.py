from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Notification, User
from backend.modules.notifications.schemas import NotificationDelivery

DELIVERY_TIMEOUT = timedelta(minutes=5)


async def claim_notifications(
    session: AsyncSession, limit: int = 20
) -> list[NotificationDelivery]:
    """Резервирует ожидающие уведомления для отправки через бота"""

    now = datetime.now(UTC)

    statement = (
        select(Notification, User.telegram_id)
        .join(User, Notification.user_id == User.id)
        .where(
            Notification.delivered_at.is_(None),
            Notification.available_at <= now,
        )
        .order_by(
            Notification.available_at,
            Notification.id,
        )
        .limit(limit)
        .with_for_update(
            of=Notification,
            skip_locked=True,
        )
    )

    result = await session.execute(statement)

    notifications: list[NotificationDelivery] = []
    for notification, telegram_id in result.all():
        delivery_token = uuid4()

        notification.delivery_token = delivery_token
        notification.available_at = now + DELIVERY_TIMEOUT
        notification.attempts += 1

        request_id = None
        if notification.event_type == "debt.return_requested":
            # notify_user добавляет ID заявки в конец ключа дедупликации.
            prefix, _, occurrence = notification.deduplication_key.rpartition(":")
            if (
                prefix == (
                    f"debt.return_requested:{notification.entity_id}:"
                    f"{notification.user_id}"
                )
                and occurrence.isdecimal()
                and 0 < int(occurrence) < 2**63
            ):
                request_id = int(occurrence)

        notifications.append(
            NotificationDelivery.model_validate(
                {
                    "id": notification.id,
                    "telegram_id": telegram_id,
                    "event_type": notification.event_type,
                    "entity_id": notification.entity_id,
                    "message": notification.message,
                    "request_id": request_id,
                    "delivery_token": delivery_token,
                    "created_at": notification.created_at,
                }
            )
        )

    await session.commit()
    return notifications


async def confirm_notification(
    session: AsyncSession,
    notification_id: int,
    delivery_token: UUID,
) -> None:
    """Подтверждает успешную доставку уведомления"""

    statement = (
        select(Notification)
        .where(Notification.id == notification_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    notification = await session.scalar(statement)
    if notification is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Уведомление не найдено",
        )

    if notification.delivery_token != delivery_token:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Недействительный идентификатор доставки",
        )

    if notification.delivered_at is not None:
        return
    notification.delivered_at = datetime.now(UTC)
    await session.commit()
