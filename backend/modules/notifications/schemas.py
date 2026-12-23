from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

NotificationType = Literal[
    "product.expiry_soon",
    "deal.requested",
    "deal.accepted",
    "deal.rejected",
    "deal.completed",
    "deal.cancelled",
    "debt.return_requested",
    "debt.return_confirmed",
    "debt.return_rejected",
    "debt.forgiven",
    "debt.annulled",
]


class NotificationCreate(BaseModel):
    """Данные для создания уведомления"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    user_id: int = Field(gt=0)
    event_type: NotificationType
    entity_id: int = Field(gt=0)
    message: str = Field(min_length=1, max_length=3000)
    deduplication_key: str = Field(min_length=1, max_length=200)


class NotificationDelivery(BaseModel):
    """Уведомление для отправки через Telegram-бота"""

    id: int
    telegram_id: int
    event_type: NotificationType
    entity_id: int
    message: str
    request_id: int | None = None
    delivery_token: UUID
    created_at: datetime


class NotificationConfirm(BaseModel):
    """Подтверждение успешной доставки уведомления"""

    model_config = ConfigDict(extra="forbid")
    delivery_token: UUID
