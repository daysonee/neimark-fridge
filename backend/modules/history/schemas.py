from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class HistoryRead(BaseModel):
    """Запись истории для отображения пользователю"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    actor_id: int
    counterparty_id: int | None
    event_type: str
    product_name: str
    unit: str
    quantity_before: Decimal
    quantity_after: Decimal
    quantity_delta: Decimal
    comment: str | None
    created_at: datetime
