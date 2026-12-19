from datetime import date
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
        """Нормализует единицы измерения"""

        return normalize_package_data(data)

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


class ImageProductDraft(BaseModel):
    """Черновик продукта, распознанного на изображении"""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str = Field(min_length=1, max_length=100)
    quantity: PositiveQuantity | None = None
    unit: Unit | None = None
    category: str | None = Field(
        default=None,
        max_length=50,
    )
    expires_on: date | None = None
    price: Decimal | None = Field(
        default=None,
        ge=0,
        max_digits=12,
        decimal_places=2,
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_package(cls, data: object) -> object:
        """Нормализует единицы измерения"""

        return normalize_package_data(data)

    @model_validator(mode="after")
    def validate_quantity(self) -> Self:
        """Проверяет количество и единицу измерения"""

        if self.quantity is None or self.unit is None:
            self.quantity = None
            self.unit = None
            return self
        if self.unit == "pcs" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Штучный продукт должен иметь целое количество")
        return self


class ImageRecognitionResponse(BaseModel):
    """Результат распознавания фотографии или чека"""

    model_config = ConfigDict(extra="forbid")

    items: list[ImageProductDraft] = Field(max_length=100)
    warnings: list[str] = Field(
        default_factory=list,
        max_length=100,
    )


def normalize_package_data(data: object) -> object:
    """Сохраняет товар, если единицу измерения нельзя определить"""

    if not isinstance(data, dict):
        return data
    unit = data.get("unit")
    if not isinstance(unit, str):
        return data

    aliases = {
        "g": "g",
        "г": "g",
        "гр": "g",
        "ml": "ml",
        "мл": "ml",
        "pcs": "pcs",
        "шт": "pcs",
    }

    normalized = aliases.get(unit.strip().lower().rstrip("."))
    if normalized is None:
        return {
            **data,
            "quantity": None,
            "unit": None,
        }
    return {
        **data,
        "unit": normalized,
    }
