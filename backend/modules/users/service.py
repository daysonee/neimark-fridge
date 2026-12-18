from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import User


async def get_user_by_id(session: AsyncSession, user_id: int) -> User | None:
    """Возвращает пользователя по id"""
    return await session.get(User, user_id)


async def get_user_by_telegram_id(
    session: AsyncSession, telegram_id: int
) -> User | None:
    """Возвращает пользователя по tg id"""
    statement = select(User).where(User.telegram_id == telegram_id)
    return await session.scalar(statement)
