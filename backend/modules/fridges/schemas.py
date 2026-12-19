from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from backend.modules.deals.schemas import DealRead
from backend.modules.debts.schemas import DebtDetailRead


class FridgeCreate(BaseModel):
    """Данные для создания общего холодильника"""

    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    room: str = Field(min_length=1, max_length=20)


class FridgeJoin(BaseModel):
    """Данные для вступления в холодильник"""

    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(min_length=1, max_length=64)
    room: str = Field(min_length=1, max_length=20)


class FridgeRead(BaseModel):
    """Информация об общем холодильнике"""

    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    created_at: datetime


class FridgeInvite(BaseModel):
    """Код приглашения в холодильник"""

    code: str


class MembershipUpdate(BaseModel):
    """Изменение номера комнаты"""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    room: str = Field(min_length=1, max_length=20)


class LeavePreview(BaseModel):
    """Последствия выхода из холодильника"""

    model_config = ConfigDict(extra="forbid")
    fridge_id: int
    deals: list[DealRead]
    debts: list[DebtDetailRead]


class LeaveRequest(BaseModel):
    """Подтверждение выхода после просмотра сделок и долгов"""

    model_config = ConfigDict(extra="forbid")
    confirm: bool = Field(strict=True)
    preview: LeavePreview


class LeaveResponse(BaseModel):
    """Результат выхода из холодильника"""

    message: str
    cancelled_deals: int
    annulled_debts: int
    hidden_products: int
