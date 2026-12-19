from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

Unit = Literal["g", "ml", "pcs"]
Visibility = Literal["private", "public"]
ExpirySource = Literal["user", "recognized", "estimated", "none"]

PositiveQuantity = Annotated[Decimal, Field(gt=0, max_digits=14, decimal_places=3)]

NonNegativeQuantity = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]


def validate_expiry_date(value: date) -> date:
    """Проверяет срок годности новой или изменяемой партии по времени Москвы"""
    if value < datetime.now(ZoneInfo("Europe/Moscow")).date():
        raise ValueError("Срок годности не может быть раньше сегодняшней даты")
    return value


ExpiryDate = Annotated[date, AfterValidator(validate_expiry_date)]


class ProductCreate(BaseModel):
    """Данные для добавления продукта"""

    model_config = ConfigDict(
        str_strip_whitespace=True,
        extra="forbid",
    )

    name: str = Field(min_length=1, max_length=100)
    quantity: PositiveQuantity
    unit: Unit

    category: str | None = Field(default=None, max_length=50)
    expires_on: ExpiryDate | None = None
    visibility: Visibility | None = None
    expiry_source: ExpirySource = "none"
    barcode: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def validate_product(self) -> Self:
        """Проверяет количество и источник срока годности"""
        if self.unit == "pcs" and self.quantity != self.quantity.to_integral_value():
            raise ValueError("Штучный продукт должен иметь целое количество")
        if self.expires_on is None and self.expiry_source != "none":
            raise ValueError("Необходимо указать дату срока годности")
        if self.expires_on is not None and self.expiry_source == "none":
            self.expiry_source = "user"
        return self


class ProductUpdate(BaseModel):
    """Изменяемые поля карточки продукта"""

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=100)
    category: str | None = Field(default=None, max_length=50)
    visibility: Visibility | None = None
    expires_on: ExpiryDate | None = None

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        """Проверяет переданные поля обновления"""
        if not self.model_fields_set:
            raise ValueError("Необходимо передать хотя бы одно поле")
        if "name" in self.model_fields_set and self.name is None:
            raise ValueError("Название не может быть пустым")
        if "visibility" in self.model_fields_set and self.visibility is None:
            raise ValueError("Необходимо указать видимость")
        return self


class ProductConsume(BaseModel):
    """Данные для полного или частичного списания"""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["full", "partial"]
    quantity: PositiveQuantity | None = None
    reason: Literal["consumed", "discarded"] = "consumed"
    comment: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_mode(self) -> Self:
        """Проверяет соответствие количества режиму списания"""
        if self.mode == "partial" and self.quantity is None:
            raise ValueError("Укажите количество для списания")
        if self.mode == "full" and self.quantity is not None:
            raise ValueError("Для полного списания количество не требуется")
        return self


class ProductAdjust(BaseModel):
    """Данные для корректировки фактического остатка"""

    model_config = ConfigDict(extra="forbid")

    remaining_quantity: NonNegativeQuantity
    reason: Literal["correction"] = "correction"
    comment: str | None = Field(default=None, max_length=500)


class ProductRead(BaseModel):
    """Карточка продукта для клиента"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    name: str
    category: str | None
    quantity: Decimal
    reserved_quantity: Decimal
    available_quantity: Decimal
    unit: Unit
    visibility: Visibility
    expires_on: date | None
    expiry_source: ExpirySource
    barcode: str | None
    created_at: datetime
    updated_at: datetime
    owner_name: str
    room: str | None


class ProductBatchCreate(BaseModel):
    """Пакетное добавление подтверждённых продуктов"""

    model_config = ConfigDict(extra="forbid")
    items: list[ProductCreate] = Field(min_length=1, max_length=100)
