from fastapi import APIRouter, HTTPException, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.fridges import membership, service
from backend.modules.fridges.schemas import (
    FridgeCreate,
    FridgeInvite,
    FridgeJoin,
    FridgeRead,
    LeavePreview,
    LeaveRequest,
    LeaveResponse,
    MembershipUpdate,
)
from backend.modules.users.schemas import MemberRead, UserRead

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


@router.patch("/current/membership")
async def edit_membership(
    data: MembershipUpdate, session: SessionDep, user: CurrentUser
) -> UserRead:
    """Изменяет номер комнаты пользователя"""
    return await membership.update_membership(session, user.id, data)


@router.get("/current/leave-preview")
async def preview_leave(session: SessionDep, user: CurrentUser) -> LeavePreview:
    """Показывает последствия выхода из холодильника"""
    return await membership.get_leave_preview(session, user)


@router.post("/current/leave")
async def leave_current_fridge(
    data: LeaveRequest, session: SessionDep, user: CurrentUser
) -> LeaveResponse:
    """Выполняет подтверждённый выход из холодильника"""
    return await membership.leave_fridge(session, user, data)
