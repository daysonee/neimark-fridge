from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.modules.products.schemas import (
    ExpiryDate,
    PositiveQuantity,
    Unit,
    Visibility,
)

ShoppingSource = Literal[
    "manual",
    "recipe",
    "debt",
    "recommendation",
    "product",
    "preset",
]


class ShoppingItemCreate(BaseModel):
    """Добавление позиции в список покупок"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    name: str = Field(min_length=1, max_length=100)
    quantity: PositiveQuantity
    unit: Unit
    category: str | None = Field(default=None, max_length=50)
    source: ShoppingSource = "manual"

    @model_validator(mode="after")
    def validate_quantity(self) -> Self:
        """Проверяет целочисленность штучных продуктов"""

        if self.unit == "pcs" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Штучный продукт должен иметь целое количество")
        return self


class ShoppingItemUpdate(BaseModel):
    """Изменение позиции списка покупок"""

    model_config = ConfigDict(extra="forbid")

    quantity: PositiveQuantity | None = None
    purchased: bool | None = None

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        """Проверяет наличие изменяемых полей"""

        if not self.model_fields_set:
            raise ValueError("Необходимо указать изменяемые поля")
        if "quantity" in self.model_fields_set and self.quantity is None:
            raise ValueError("Количество не может быть пустым")
        if "purchased" in self.model_fields_set and self.purchased is None:
            raise ValueError("Статус покупки не может быть пустым")
        return self


class ShoppingItemRead(BaseModel):
    """Позиция списка покупок"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    quantity: PositiveQuantity
    unit: Unit
    category: str | None
    purchased: bool
    source: ShoppingSource
    created_at: datetime
    updated_at: datetime


class ShoppingTransferItem(BaseModel):
    """Подтверждённая карточка купленного продукта"""

    model_config = ConfigDict(extra="forbid")

    item_id: int = Field(gt=0)
    quantity: PositiveQuantity
    expires_on: ExpiryDate | None = None
    visibility: Visibility = "private"


class ShoppingTransferRequest(BaseModel):
    """Перенос выбранных покупок в холодильник"""

    model_config = ConfigDict(extra="forbid")

    items: list[ShoppingTransferItem] = Field(
        min_length=1,
        max_length=100,
    )

    @model_validator(mode="after")
    def validate_items(self) -> Self:
        """Запрещает повторный перенос одной позиции"""

        ids = {item.item_id for item in self.items}
        if len(ids) != len(self.items):
            raise ValueError("Позиции покупки не должны повторяться")
        return self
