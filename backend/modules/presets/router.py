from fastapi import APIRouter, Query, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.presets import service
from backend.modules.presets.schemas import (
    PresetCreate,
    PresetRead,
    PresetUpdate,
)

router = APIRouter(
    prefix="/presets",
    tags=["Presets"],
)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_preset(
    data: PresetCreate,
    user: CurrentUser,
    session: SessionDep,
) -> PresetRead:
    return await service.create_preset(session, user.id, data)


@router.get("")
async def get_presets(
    user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[PresetRead]:
    return await service.get_presets(
        session,
        user.id,
        limit,
        offset,
    )


@router.patch("/{preset_id}")
async def update_preset(
    preset_id: int,
    data: PresetUpdate,
    user: CurrentUser,
    session: SessionDep,
) -> PresetRead:
    return await service.update_preset(
        session,
        user.id,
        preset_id,
        data,
    )


@router.delete("/{preset_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_preset(
    preset_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> None:
    await service.delete_preset(
        session,
        user.id,
        preset_id,
    )
