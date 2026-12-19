from datetime import datetime
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.modules.products.schemas import PositiveQuantity, Unit


class PresetItemCreate(BaseModel):
    """Данные позиции продуктового набора"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        from_attributes=True,
    )

    name: str = Field(min_length=1, max_length=100)
    quantity: PositiveQuantity
    unit: Unit
    category: str | None = Field(default=None, max_length=50)
    barcode: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def validate_quantity(self) -> Self:
        """Проверяет целочисленность количества штучных продуктов"""
        if self.unit == "pcs" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Штучный продукт должен иметь целое количество")
        return self


class PresetCreate(BaseModel):
    """Данные для создания продуктового набора"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    name: str = Field(min_length=1, max_length=100)
    items: list[PresetItemCreate] = Field(
        min_length=1,
        max_length=100,
    )


class PresetUpdate(BaseModel):
    """Данные для изменения продуктового набора"""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
    )

    name: str | None = Field(default=None, min_length=1, max_length=100)
    items: list[PresetItemCreate] | None = Field(
        default=None,
        min_length=1,
        max_length=100,
    )

    @model_validator(mode="after")
    def validate_changes(self) -> Self:
        """Проверяет наличие изменений"""
        if self.name is None and self.items is None:
            raise ValueError("Укажите хотя бы одно изменение")
        return self


class PresetRead(BaseModel):
    """Информация о продуктовом наборе"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    items: list[PresetItemCreate]
    created_at: datetime
    updated_at: datetime
