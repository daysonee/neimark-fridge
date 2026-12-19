from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import User, UserSettings
from backend.modules.users.schemas import SettingsRead, SettingsUpdate


async def get_user_by_id(session: AsyncSession, user_id: int) -> User | None:
    """Возвращает пользователя по id"""
    return await session.get(User, user_id)


async def get_user_by_telegram_id(
    session: AsyncSession, telegram_id: int
) -> User | None:
    """Возвращает пользователя по tg id"""
    statement = select(User).where(User.telegram_id == telegram_id)
    return await session.scalar(statement)


async def get_settings(session: AsyncSession, user_id: int) -> SettingsRead:
    """Возвращает настройки пользователя или значения по умолчанию"""
    settings = await session.get(UserSettings, user_id)
    if settings is None:
        return SettingsRead()
    return SettingsRead.model_validate(settings)


async def update_settings(
    session: AsyncSession, user_id: int, data: SettingsUpdate
) -> SettingsRead:
    """Обновляет только переданные настройки пользователя"""
    changes = data.model_dump(exclude_unset=True)
    statement = (
        insert(UserSettings)
        .values(user_id=user_id, **changes)
        .on_conflict_do_update(index_elements=[UserSettings.user_id], set_=changes)
        .returning(UserSettings)
        .execution_options(populate_existing=True)
    )
    settings = (await session.scalars(statement)).one()
    result = SettingsRead.model_validate(settings)
    await session.commit()
    return result
