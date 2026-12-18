from fastapi import APIRouter

from backend.core.dependencies import CurrentUser
from backend.modules.users.schemas import UserRead

router = APIRouter(tags=["Users"])


@router.get("/me")
async def get_me(user: CurrentUser) -> UserRead:
    """Возвращает профиль текущего пользователя"""
    return UserRead.model_validate(user)
