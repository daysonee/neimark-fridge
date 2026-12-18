from fastapi import APIRouter, HTTPException, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.fridges import service
from backend.modules.fridges.schemas import (
    FridgeCreate,
    FridgeInvite,
    FridgeJoin,
    FridgeRead,
)
from backend.modules.users.schemas import MemberRead

router = APIRouter(prefix="/fridges", tags=["Fridges"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_fridge(
    data: FridgeCreate, session: SessionDep, user: CurrentUser
) -> FridgeRead:
    """Создает холодильник"""
    fridge = await service.create_fridge(session, user.id, data)
    return FridgeRead.model_validate(fridge)


@router.post("/join")
async def join_fridge(
    data: FridgeJoin, session: SessionDep, user: CurrentUser
) -> FridgeRead:
    """Присоединяет пользователя по коду"""
    fridge = await service.join_fridge(session, user.id, data)
    return FridgeRead.model_validate(fridge)


@router.get("/current")
async def get_current_fridge(
    session: SessionDep, user: CurrentUser
) -> FridgeRead | None:
    """Возвращает текущий холодильник"""
    fridge = await service.get_current_fridge(session, user)
    return FridgeRead.model_validate(fridge) if fridge is not None else None


@router.get("/current/members")
async def get_members(session: SessionDep, user: CurrentUser) -> list[MemberRead]:
    """Возвращает участников холодильника"""
    members = await service.get_fridge_members(session, user)
    return [MemberRead.model_validate(member) for member in members]


@router.get("/current/invite")
async def get_invite(session: SessionDep, user: CurrentUser) -> FridgeInvite:
    """Возвращает код приглашения"""
    fridge = await service.get_current_fridge(session, user)
    if fridge is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Холодильник не найден",
        )
    return FridgeInvite(code=fridge.invite_code)
