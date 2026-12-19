from datetime import UTC, datetime

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models import Preset, PresetItem
from backend.modules.presets.schemas import (
    PresetCreate,
    PresetItemCreate,
    PresetRead,
    PresetUpdate,
)


def create_preset_items(items: list[PresetItemCreate]) -> list[PresetItem]:
    """Создаёт позиции продуктового набора"""
    return [PresetItem(**item.model_dump()) for item in items]


async def get_owned_preset(
    session: AsyncSession,
    user_id: int,
    preset_id: int,
) -> Preset:
    """Получает набор пользователя и блокирует его до конца транзакции"""
    statement = (
        select(Preset)
        .where(
            Preset.id == preset_id,
            Preset.user_id == user_id,
        )
        .options(selectinload(Preset.items))
        .with_for_update()
        .execution_options(populate_existing=True)
    )

    preset = await session.scalar(statement)
    if preset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Продуктовый набор не найден",
        )

    return preset


async def create_preset(
    session: AsyncSession,
    user_id: int,
    data: PresetCreate,
) -> PresetRead:
    """Создаёт новый продуктовый набор"""
    preset = Preset(
        user_id=user_id,
        name=data.name,
        items=create_preset_items(data.items),
    )

    session.add(preset)
    await session.flush()
    result = PresetRead.model_validate(preset)
    await session.commit()
    return result


async def get_presets(
    session: AsyncSession,
    user_id: int,
    limit: int = 50,
    offset: int = 0,
) -> list[PresetRead]:
    """Возвращает наборы пользователя в порядке последнего изменения"""
    statement = (
        select(Preset)
        .where(Preset.user_id == user_id)
        .options(selectinload(Preset.items))
        .order_by(Preset.updated_at.desc(), Preset.id.desc())
        .limit(limit)
        .offset(offset)
    )

    result = await session.scalars(statement)
    return [PresetRead.model_validate(preset) for preset in result]


async def update_preset(
    session: AsyncSession,
    user_id: int,
    preset_id: int,
    data: PresetUpdate,
) -> PresetRead:
    """Обновляет название или состав продуктового набора"""
    preset = await get_owned_preset(session, user_id, preset_id)

    if data.name is not None:
        preset.name = data.name
    if data.items is not None:
        preset.items = create_preset_items(data.items)

    preset.updated_at = datetime.now(UTC)
    await session.flush()
    result = PresetRead.model_validate(preset)
    await session.commit()
    return result


async def delete_preset(
    session: AsyncSession,
    user_id: int,
    preset_id: int,
) -> None:
    """Удаляет продуктовый набор и его позиции"""
    preset = await get_owned_preset(session, user_id, preset_id)

    await session.delete(preset)
    await session.commit()
