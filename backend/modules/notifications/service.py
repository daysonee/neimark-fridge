from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Notification, Product
from backend.modules.notifications.schemas import (
    NotificationCreate,
    NotificationType,
)
from backend.modules.users.schemas import SettingsRead
from backend.modules.users.service import get_settings


def notification_enabled(settings: SettingsRead, event_type: NotificationType) -> bool:
    """Проверяет разрешение на отправку уведомления"""

    if event_type == "product.expiry_soon":
        return settings.notify_expiry
    if event_type.startswith("deal."):
        return settings.notify_deals
    if event_type.startswith("debt."):
        return settings.notify_debt_returns

    return False


async def create_notification(
    session: AsyncSession,
    data: NotificationCreate,
    *,
    settings: SettingsRead | None = None,
) -> None:
    """Создаёт уведомление с учётом персональных настроек"""

    if settings is None:
        settings = await get_settings(session, data.user_id)
    if not notification_enabled(settings, data.event_type):
        return

    statement = (
        insert(Notification)
        .values(**data.model_dump())
        .on_conflict_do_nothing(
            index_elements=[Notification.deduplication_key],
        )
    )

    await session.execute(statement)


async def notify_user(
    session: AsyncSession,
    user_id: int,
    event_type: NotificationType,
    entity_id: int,
    message: str,
    *,
    occurrence: str | None = None,
    settings: SettingsRead | None = None,
) -> None:
    """Формирует и создаёт уведомление пользователя"""

    key = f"{event_type}:{entity_id}:{user_id}"

    if occurrence is not None:
        key += f":{occurrence}"

    await create_notification(
        session,
        NotificationCreate(
            user_id=user_id,
            event_type=event_type,
            entity_id=entity_id,
            message=message,
            deduplication_key=key,
        ),
        settings=settings,
    )


async def check_expiring_products(session: AsyncSession) -> None:
    """Создаёт уведомления о приближении срока годности продуктов"""

    today = datetime.now(ZoneInfo("Europe/Moscow")).date()
    statement = select(Product).where(
        Product.quantity > 0,
        Product.expires_on.between(today, today + timedelta(days=30)),
    )
    products = await session.scalars(statement)
    settings_cache: dict[int, SettingsRead] = {}

    for product in products:
        if product.expires_on is None:
            continue

        if product.owner_id not in settings_cache:
            settings_cache[product.owner_id] = await get_settings(
                session, product.owner_id
            )
        settings = settings_cache[product.owner_id]
        days_left = (product.expires_on - today).days
        if not settings.notify_expiry or days_left > settings.expiry_notification_days:
            continue

        expiry_date = product.expires_on.strftime("%d.%m.%Y")
        if product.expiry_source == "estimated":
            message = (
                f"Ориентировочный срок годности продукта «{product.name}» "
                f"— {expiry_date}. Проверьте фактический срок на упаковке."
            )
        else:
            message = f"Срок годности продукта «{product.name}» — {expiry_date}."

        await notify_user(
            session,
            product.owner_id,
            "product.expiry_soon",
            product.id,
            message,
            occurrence=product.expires_on.isoformat(),
            settings=settings,
        )

    await session.commit()
