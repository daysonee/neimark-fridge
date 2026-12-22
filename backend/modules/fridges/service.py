import secrets

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Fridge, User
from backend.modules.fridges.schemas import FridgeCreate, FridgeJoin


async def get_locked_user(session: AsyncSession, user_id: int) -> User:
    """Блокирует запись пользователя до завершения транзакции"""
    statement = (
        select(User)
        .where(User.id == user_id)
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    user = await session.scalar(statement)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Пользователь не найден"
        )
    return user


async def lock_fridge(session: AsyncSession, fridge_id: int) -> None:
    """Блокирует создание новых сделок на время выхода участника"""
    statement = (
        select(Fridge.id).where(Fridge.id == fridge_id).with_for_update(key_share=True)
    )
    if await session.scalar(statement) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Холодильник не найден"
        )


async def create_fridge(
    session: AsyncSession, user_id: int, data: FridgeCreate
) -> Fridge:
    """Создает холодильник и присоединяет к нему пользователя"""
    user = await get_locked_user(session, user_id)

    if user.fridge_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь уже состоит в холодильнике",
        )

    fridge = Fridge(
        name=data.name,
        creator_id=user.id,
        invite_code=secrets.token_urlsafe(16),
    )

    session.add(fridge)
    await session.flush()
    user.fridge_id = fridge.id
    user.room = data.room
    await session.commit()
    return fridge


async def join_fridge(session: AsyncSession, user_id: int, data: FridgeJoin) -> Fridge:
    """Присоединяет пользователя к холодильнику по коду"""
    user = await get_locked_user(session, user_id)

    if user.fridge_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь уже состоит в холодильнике",
        )

    statement = select(Fridge).where(Fridge.invite_code == data.code)
    fridge = await session.scalar(statement)

    if fridge is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Неверный код приглашения"
        )

    user.fridge_id = fridge.id
    user.room = data.room
    await session.commit()
    return fridge


async def get_current_fridge(session: AsyncSession, user: User) -> Fridge | None:
    """Возвращает текущий холодильник пользователя"""
    if user.fridge_id is None:
        return None
    return await session.get(Fridge, user.fridge_id)


async def get_fridge_members(session: AsyncSession, user: User) -> list[User]:
    """Возвращает участников холодильника пользователя"""
    if user.fridge_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Пользователь не состоит в холодильнике",
        )

    statement = (
        select(User)
        .where(User.fridge_id == user.fridge_id)
        .order_by(User.room, User.name)
    )
    result = await session.scalars(statement)
    return list(result.all())
