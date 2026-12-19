from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from backend.modules.products.schemas import (
    NonNegativeQuantity,
    PositiveQuantity,
    Unit,
)

DebtStatus = Literal[
    "active",
    "paid",
    "forgiven",
    "annulled",
]

DebtRole = Literal["debtor", "creditor"]

ReturnStatus = Literal[
    "pending",
    "confirmed",
    "rejected",
    "cancelled",
]


class DebtReturnCreate(BaseModel):
    """Количество возвращаемого продукта"""

    model_config = ConfigDict(extra="forbid")

    quantity: PositiveQuantity


class DebtReturnRead(BaseModel):
    """Информация о возврате продукта"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    debt_id: int
    initiated_by: int
    quantity: PositiveQuantity
    status: ReturnStatus
    created_at: datetime
    resolved_at: datetime | None


class DebtRead(BaseModel):
    """Информация о задолженности"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    deal_item_id: int
    fridge_id: int
    creditor_id: int
    debtor_id: int
    product_name: str
    unit: Unit
    original_quantity: PositiveQuantity
    remaining_quantity: NonNegativeQuantity
    status: DebtStatus
    due_date: date | None
    created_at: datetime
    closed_at: datetime | None
    close_reason: str | None = None


class DebtDetailRead(DebtRead):
    """Задолженность с историей возвратов"""

    returns: list[DebtReturnRead]
