from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.modules.products.schemas import PositiveQuantity, Unit

DealType = Literal["gift", "swap", "loan"]

DealStatus = Literal[
    "pending",
    "accepted",
    "completed",
    "rejected",
    "cancelled",
]


class DealCreate(BaseModel):
    """Прямой запрос продукта у соседа"""

    model_config = ConfigDict(extra="forbid")
    deal_type: DealType
    product_id: int = Field(gt=0)
    quantity: PositiveQuantity
    offered_product_id: int | None = Field(default=None, gt=0)
    offered_quantity: PositiveQuantity | None = None
    due_date: date | None = None

    @model_validator(mode="after")
    def validate_deal(self) -> Self:
        """Проверяет соответствие параметров типу сделки"""

        if self.deal_type == "swap":
            if self.offered_product_id is None or self.offered_quantity is None:
                raise ValueError("Для обмена необходимо указать встречный продукт")
            if self.product_id == self.offered_product_id:
                raise ValueError("Нельзя обменять продукт на самого себя")
        elif self.offered_product_id is not None or self.offered_quantity is not None:
            raise ValueError("Встречный продукт допустим только при обмене")

        if self.deal_type != "loan" and self.due_date is not None:
            raise ValueError("Срок возврата допустим только при одалживании")
        return self


class DealItemRead(BaseModel):
    """Информация о передаваемом продукте"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    sender_id: int
    receiver_id: int
    product_name: str
    quantity: PositiveQuantity
    unit: Unit


class DealRead(BaseModel):
    """Информация о сделке"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    fridge_id: int
    initiator_id: int
    recipient_id: int
    deal_type: DealType
    status: DealStatus
    initiator_confirmed: bool
    recipient_confirmed: bool
    due_date: date | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    close_reason: str | None = None
    items: list[DealItemRead]
