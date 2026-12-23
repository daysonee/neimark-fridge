from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models import Debt, DebtReturn
from backend.modules.debts.schemas import (
    DebtDetailRead,
    DebtRead,
    DebtReturnCreate,
    DebtRole,
)
from backend.modules.notifications.service import notify_user


async def get_user_debt(
    session: AsyncSession,
    user_id: int,
    debt_id: int,
    *,
    lock: bool = False,
) -> Debt:
    """Получает задолженность, доступную участнику"""

    statement = (
        select(Debt)
        .where(
            Debt.id == debt_id,
            or_(
                Debt.creditor_id == user_id,
                Debt.debtor_id == user_id,
            ),
        )
        .options(selectinload(Debt.returns))
        .execution_options(populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update()
    debt = await session.scalar(statement)
    if debt is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Задолженность не найдена",
        )
    return debt


async def get_debts(
    session: AsyncSession,
    user_id: int,
    role: DebtRole | None = None,
    limit: int = 50,
    offset: int = 0,
    *,
    active_only: bool = False,
) -> list[DebtRead]:
    """Возвращает задолженности пользователя"""

    statement = select(Debt)
    if active_only:
        statement = statement.where(Debt.status == "active")

    if role == "debtor":
        statement = statement.where(Debt.debtor_id == user_id)
    elif role == "creditor":
        statement = statement.where(Debt.creditor_id == user_id)
    else:
        statement = statement.where(
            or_(
                Debt.creditor_id == user_id,
                Debt.debtor_id == user_id,
            )
        )
    statement = (
        statement.order_by(
            Debt.created_at.desc(),
            Debt.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    result = await session.scalars(statement)
    return [DebtRead.model_validate(debt) for debt in result.all()]


def validate_active_debt(debt: Debt) -> None:
    """Проверяет возможность изменения задолженности"""

    if debt.status != "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Задолженность уже закрыта",
        )


def validate_creditor(debt: Debt, user_id: int) -> None:
    """Проверяет права кредитора"""
    if debt.creditor_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Операция доступна только кредитору",
        )


def validate_return_quantity(debt: Debt, quantity: Decimal) -> None:
    """Проверяет количество возвращаемого продукта"""

    if quantity <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Количество должно быть положительным",
        )
    if debt.unit == "pcs" and quantity != quantity.to_integral_value():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Штучный продукт возвращается целым количеством",
        )
    if quantity > debt.remaining_quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Количество превышает остаток задолженности",
        )


def get_pending_return(debt: Debt) -> DebtReturn | None:
    """Находит ожидающую подтверждения заявку"""

    return next(
        (item for item in debt.returns if item.status == "pending"),
        None,
    )


def is_repeated_operation(
    debt: Debt,
    operation_id: UUID,
    user_id: int,
    quantity: Decimal,
) -> bool:
    """Проверяет повторную отправку операции возврата"""

    previous = next(
        (item for item in debt.returns if item.operation_id == operation_id), None
    )

    if previous is None:
        return False
    if previous.initiated_by != user_id or previous.quantity != quantity:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Идентификатор операции уже использован",
        )
    return True


def apply_return(debt: Debt, quantity: Decimal) -> None:
    """Уменьшает остаток и закрывает полностью погашенный долг"""

    validate_return_quantity(debt, quantity)
    debt.remaining_quantity -= quantity
    if debt.remaining_quantity == 0:
        debt.status = "paid"
        debt.closed_at = datetime.now(UTC)


async def commit_debt(session: AsyncSession, debt: Debt) -> DebtDetailRead:
    """Сохраняет задолженность и историю возвратов"""

    await session.flush()
    result = DebtDetailRead.model_validate(debt)
    await session.commit()
    return result


async def request_debt_return(
    session: AsyncSession,
    user_id: int,
    debt_id: int,
    data: DebtReturnCreate,
    operation_id: UUID,
) -> DebtDetailRead:
    """Создаёт заявку должника на возврат продукта"""

    debt = await get_user_debt(
        session,
        user_id,
        debt_id,
        lock=True,
    )
    if debt.debtor_id != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Создать заявку может только должник",
        )
    if is_repeated_operation(
        debt,
        operation_id,
        user_id,
        data.quantity,
    ):
        return DebtDetailRead.model_validate(debt)
    validate_active_debt(debt)
    validate_return_quantity(debt, data.quantity)
    if get_pending_return(debt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Уже существует заявка на возврат",
        )
    return_request = DebtReturn(
        operation_id=operation_id,
        initiated_by=user_id,
        quantity=data.quantity,
        status="pending",
    )
    debt.returns.append(return_request)
    await session.flush()
    unit = {"pcs": "шт", "g": "г", "ml": "мл"}[debt.unit]
    await notify_user(
        session,
        debt.creditor_id,
        "debt.return_requested",
        debt.id,
        f"Заявка на возврат по долгу №{debt.id}. "
        f"«{debt.product_name}» — {data.quantity.normalize():f} {unit}.",
        occurrence=str(return_request.id),
    )
    return await commit_debt(session, debt)


async def resolve_return_request(
    session: AsyncSession,
    user_id: int,
    debt_id: int,
    request_id: int,
    *,
    approve: bool,
) -> DebtDetailRead:
    """Подтверждает или отклоняет заявку на возврат"""

    debt = await get_user_debt(
        session,
        user_id,
        debt_id,
        lock=True,
    )
    validate_creditor(debt, user_id)
    return_request = next(
        (item for item in debt.returns if item.id == request_id),
        None,
    )
    if return_request is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Заявка на возврат не найдена",
        )
    if return_request.initiated_by != debt.debtor_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Эта операция не является заявкой должника",
        )
    target_status = "confirmed" if approve else "rejected"
    if return_request.status == target_status:
        return DebtDetailRead.model_validate(debt)
    validate_active_debt(debt)
    if return_request.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Заявка уже обработана",
        )
    if approve:
        apply_return(debt, return_request.quantity)
    return_request.status = target_status
    return_request.resolved_at = datetime.now(UTC)
    await notify_user(
        session,
        debt.debtor_id,
        "debt.return_confirmed" if approve else "debt.return_rejected",
        debt.id,
        f"Возврат по долгу №{debt.id} подтверждён."
        if approve
        else f"Заявка на возврат долга №{debt.id} отклонена.",
        occurrence=str(return_request.id),
    )
    return await commit_debt(session, debt)


async def register_direct_return(
    session: AsyncSession,
    user_id: int,
    debt_id: int,
    data: DebtReturnCreate,
    operation_id: UUID,
) -> DebtDetailRead:
    """Регистрирует возврат непосредственно кредитором"""

    debt = await get_user_debt(
        session,
        user_id,
        debt_id,
        lock=True,
    )
    validate_creditor(debt, user_id)
    if is_repeated_operation(
        debt,
        operation_id,
        user_id,
        data.quantity,
    ):
        return DebtDetailRead.model_validate(debt)
    validate_active_debt(debt)
    if get_pending_return(debt) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сначала обработайте существующую заявку на возврат",
        )
    apply_return(debt, data.quantity)
    return_record = DebtReturn(
        operation_id=operation_id,
        initiated_by=user_id,
        quantity=data.quantity,
        status="confirmed",
        resolved_at=datetime.now(UTC),
    )
    debt.returns.append(return_record)
    await session.flush()
    await notify_user(
        session,
        debt.debtor_id,
        "debt.return_confirmed",
        debt.id,
        f"Кредитор зарегистрировал возврат по долгу №{debt.id}.",
        occurrence=str(return_record.id),
    )
    return await commit_debt(session, debt)


async def forgive_debt(
    session: AsyncSession,
    user_id: int,
    debt_id: int,
) -> DebtDetailRead:
    """Прощает непогашенный остаток задолженности"""

    debt = await get_user_debt(
        session,
        user_id,
        debt_id,
        lock=True,
    )
    validate_creditor(debt, user_id)
    if debt.status == "forgiven":
        return DebtDetailRead.model_validate(debt)
    validate_active_debt(debt)
    now = datetime.now(UTC)
    pending_return = get_pending_return(debt)
    if pending_return is not None:
        pending_return.status = "cancelled"
        pending_return.resolved_at = now
    debt.status = "forgiven"
    debt.closed_at = now
    await notify_user(
        session,
        debt.debtor_id,
        "debt.forgiven",
        debt.id,
        f"Вам простили долг №{debt.id}. Продукт «{debt.product_name}».",
    )
    return await commit_debt(session, debt)
