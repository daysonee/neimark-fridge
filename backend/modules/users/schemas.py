from pydantic import BaseModel, ConfigDict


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
