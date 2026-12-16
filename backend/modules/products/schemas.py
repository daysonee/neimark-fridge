from datetime import date
from decimal import Decimal
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator


class ProductCreate(BaseModel):
    """Схема для создания продукта"""

    name: str = Field(min_length=1, max_length=100)
    quantity: Decimal = Field(gt=0)
    unit: Literal["g", "ml", "pcs"]
    category: str | None = Field(default=None, max_length=50)
    expires_on: date | None = None
    visibility: Literal["private", "public"] | None = None

    @field_validator("name", mode="before")
    @classmethod
    def validate_name(cls, value: object) -> str:
        if not isinstance(value, str):
            raise ValueError("Имя продукта должно быть строкой")

        value = value.strip()

        if not value:
            raise ValueError("Имя продукта не может быть пустым")

        return value

    @model_validator(mode="after")
    def validate_quantity(self) -> Self:
        if self.unit == "pcs" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Количество должно быть целым числом штук")

        return self
