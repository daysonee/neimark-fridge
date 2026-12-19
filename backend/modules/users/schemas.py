from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.modules.products.schemas import Visibility


class UserRead(BaseModel):
    """Профиль текущего пользователя"""

    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    username: str | None
    room: str | None
    fridge_id: int | None


class MemberRead(BaseModel):
    """Информация об участнике общего холодильника"""

    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    room: str | None


class SettingsRead(BaseModel):
    """Настройки продуктов, рецептов и уведомлений"""

    model_config = ConfigDict(from_attributes=True, extra="forbid", strict=True)

    default_visibility: Visibility = "private"
    default_expiry_days: int | None = Field(default=None, ge=1, le=365)
    allow_neighbor_products: bool = False
    allow_extra_purchases: bool = False
    prioritize_expiring: bool = True
    servings: int = Field(default=1, ge=1, le=6)
    max_cooking_minutes: int = Field(default=60, ge=5, le=180)
    notify_expiry: bool = True
    notify_deals: bool = True
    notify_debt_returns: bool = True
    expiry_notification_days: int = Field(default=2, ge=0, le=30)


class SettingsUpdate(SettingsRead):
    """Данные для частичного обновления настроек"""

    @model_validator(mode="after")
    def validate_changes(self) -> Self:
        """Проверяет, что указана хотя бы одна настройка"""
        if not self.model_fields_set:
            raise ValueError("Укажите хотя бы одну настройку")
        return self
