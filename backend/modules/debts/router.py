from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, status

from backend.core.dependencies import CurrentUser, SessionDep
from backend.modules.debts.schemas import (
    DebtDetailRead,
    DebtRead,
    DebtReturnCreate,
    DebtRole,
)
from backend.modules.debts.service import (
    forgive_debt,
    get_debts,
    get_user_debt,
    register_direct_return,
    request_debt_return,
    resolve_return_request,
)

router = APIRouter(prefix="/debts", tags=["Debts"])

OperationId = Annotated[UUID, Header(alias="Idempotency-Key")]


@router.get("")
async def list_user_debts(
    user: CurrentUser,
    session: SessionDep,
    role: DebtRole | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DebtRead]:
    """Возвращает задолженности пользователя"""

    return await get_debts(
        session,
        user.id,
        role,
        limit,
        offset,
    )


@router.get("/{debt_id}")
async def get_debt_details(
    debt_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DebtDetailRead:
    """Возвращает задолженность и историю возвратов"""

    debt = await get_user_debt(
        session,
        user.id,
        debt_id,
    )
    return DebtDetailRead.model_validate(debt)


@router.post(
    "/{debt_id}/return-requests",
    status_code=status.HTTP_201_CREATED,
)
async def create_return_request(
    debt_id: int,
    data: DebtReturnCreate,
    operation_id: OperationId,
    user: CurrentUser,
    session: SessionDep,
) -> DebtDetailRead:
    """Создаёт заявку на возврат продукта"""

    return await request_debt_return(
        session,
        user.id,
        debt_id,
        data,
        operation_id,
    )


@router.post("/{debt_id}/return-requests/{request_id}/confirm")
async def confirm_return_request(
    debt_id: int,
    request_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DebtDetailRead:
    """Подтверждает возврат продукта"""

    return await resolve_return_request(
        session,
        user.id,
        debt_id,
        request_id,
        approve=True,
    )


@router.post("/{debt_id}/return-requests/{request_id}/reject")
async def reject_return_request(
    debt_id: int,
    request_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DebtDetailRead:
    """Отклоняет заявку на возврат продукта"""

    return await resolve_return_request(
        session,
        user.id,
        debt_id,
        request_id,
        approve=False,
    )


@router.post("/{debt_id}/returns")
async def create_direct_return(
    debt_id: int,
    data: DebtReturnCreate,
    operation_id: OperationId,
    user: CurrentUser,
    session: SessionDep,
) -> DebtDetailRead:
    """Подтверждает возврат без заявки должника"""

    return await register_direct_return(
        session,
        user.id,
        debt_id,
        data,
        operation_id,
    )


@router.post("/{debt_id}/forgive")
async def forgive_user_debt(
    debt_id: int,
    user: CurrentUser,
    session: SessionDep,
) -> DebtDetailRead:
    """Прощает остаток задолженности"""

    return await forgive_debt(
        session,
        user.id,
        debt_id,
    )
