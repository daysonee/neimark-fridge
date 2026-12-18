from typing import Literal

from pydantic import BaseModel, Field

from backend.modules.users.schemas import UserRead


class TelegramAuthRequest(BaseModel):
    """Данные авторизации тг мини ап"""

    init_data: str = Field(min_length=1, max_length=16384)


class TelegramUser(BaseModel):
    """Проверенные данные пользователя тг"""

    id: int = Field(gt=0, le=2**63 - 1)
    first_name: str = Field(min_length=1, max_length=128)
    username: str | None = Field(default=None, max_length=64)


class AuthResponse(BaseModel):
    """Результат успешной авторизации"""

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserRead
