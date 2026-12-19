from fastapi import APIRouter, Query, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.deals.schemas import DealCreate, DealRead
from backend.modules.deals.service import (
    accept_deal,
    cancel_deal,
    confirm_deal,
    create_deal,
    get_deals,
    get_user_deal,
    reject_deal,
    withdraw_confirmation,
)

router = APIRouter(prefix="/deals", tags=["Deals"])


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user_deal(
    data: DealCreate, user: CurrentUser, session: SessionDep
) -> DealRead:
    """Создаёт запрос продукта у соседа"""

    return await create_deal(session, user, data)


@router.get("")
async def list_user_deals(
    user: CurrentUser,
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> list[DealRead]:
    """Возвращает сделки пользователя"""

    return await get_deals(session, user.id, limit, offset)


@router.get("/{deal_id}")
async def get_deal_details(
    deal_id: int, user: CurrentUser, session: SessionDep
) -> DealRead:
    """Возвращает подробности сделки"""

    deal = await get_user_deal(session, user.id, deal_id)
    return DealRead.model_validate(deal)


@router.post("/{deal_id}/accept")
async def accept_user_deal(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DealRead:
    """Принимает сделку"""

    return await accept_deal(session, user.id, deal_id)


@router.post("/{deal_id}/reject")
async def reject_user_deal(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DealRead:
    """Отклоняет сделку"""

    return await reject_deal(session, user.id, deal_id)


@router.post("/{deal_id}/cancel")
async def cancel_user_deal(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DealRead:
    """Отменяет сделку"""

    return await cancel_deal(session, user.id, deal_id)


@router.post("/{deal_id}/confirm")
async def confirm_user_deal(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DealRead:
    """Подтверждает физическую передачу продуктов"""

    return await confirm_deal(session, user.id, deal_id)


@router.post("/{deal_id}/withdraw-confirmation")
async def withdraw_user_confirmation(
    deal_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DealRead:
    """Отзывает подтверждение текущего участника"""

    return await withdraw_confirmation(
        session,
        user.id,
        deal_id,
    )
