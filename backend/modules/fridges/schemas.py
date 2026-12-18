from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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
