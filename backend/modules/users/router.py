from fastapi import APIRouter

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.users import service
from backend.modules.users.schemas import SettingsRead, SettingsUpdate, UserRead

router = APIRouter(tags=["Users"])


@router.get("/me")
async def get_me(user: CurrentUser) -> UserRead:
    """Возвращает профиль текущего пользователя"""
    return UserRead.model_validate(user)


@router.get("/me/settings")
async def get_settings(session: SessionDep, user: CurrentUser) -> SettingsRead:
    """Возвращает настройки пользователя или значения по умолчанию"""
    return await service.get_settings(session, user.id)


@router.patch("/me/settings")
async def update_settings(
    data: SettingsUpdate, session: SessionDep, user: CurrentUser
) -> SettingsRead:
    """Обновляет только переданные настройки пользователя"""
    return await service.update_settings(session, user.id, data)
