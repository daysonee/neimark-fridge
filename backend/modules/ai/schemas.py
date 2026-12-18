from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.modules.products.schemas import PositiveQuantity, Unit


class RecognitionRequest(BaseModel):
    """Текстовое описание покупок"""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    text: str = Field(min_length=1, max_length=3000)


class ProductDraft(BaseModel):
    """Черновик продукта, полученный от нейросети"""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    quantity: PositiveQuantity | None = None
    unit: Unit | None = None
    category: str | None = Field(default=None, max_length=50)
    expires_on: None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_package(cls, data: object) -> object:
        """Обрабатывает упаковки с неизвестной массой или объёмом"""
        if isinstance(data, dict):
            unit = data.get("unit")
            if isinstance(unit, str) and unit.strip().lower() in (
                "pack",
                "package",
                "пачка",
                "упаковка",
                "уп",
                "null",
            ):
                return {**data, "quantity": None, "unit": None}
        return data

    @model_validator(mode="after")
    def validate_quantity(self) -> Self:
        """Проверяет корректность количества штучного продукта."""
        quantity: Decimal | None = self.quantity
        if (
            self.unit == "pcs"
            and quantity is not None
            and quantity != quantity.to_integral_value()
        ):
            raise ValueError("Штучный продукт должен иметь целое количество")
        return self


class RecognitionResponse(BaseModel):
    """Результат распознавания покупок"""

    model_config = ConfigDict(extra="forbid")
    items: list[ProductDraft] = Field(max_length=100)
    warnings: list[str] = Field(default_factory=list, max_length=100)
