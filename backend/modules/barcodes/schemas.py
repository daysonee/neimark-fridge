from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from backend.modules.products.schemas import PositiveQuantity, Unit


class ExternalProduct(BaseModel):
    """Данные продукта из Open Food Facts"""

    product_name_ru: str | None = None
    product_name: str | None = None
    brands: str | None = None
    categories_tags_ru: list[str] | None = None
    product_quantity: Decimal | None = None
    product_quantity_unit: str | None = None


class ExternalResponse(BaseModel):
    """Ответ внешнего сервиса Open Food Facts"""

    status: Literal[0, 1]
    product: ExternalProduct | None = None


class BarcodeDraft(BaseModel):
    """Предварительная карточка найденного продукта"""

    barcode: str
    name: str | None
    brand: str | None
    category: str | None
    quantity: PositiveQuantity | None
    unit: Unit | None
    expires_on: None = None

    warnings: list[str] = Field(default_factory=list)
