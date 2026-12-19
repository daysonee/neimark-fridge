from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.models import Deal, Debt, Product, User
from backend.modules.deals.schemas import DealRead
from backend.modules.debts.schemas import DebtDetailRead
from backend.modules.fridges.schemas import (
    LeavePreview,
    LeaveRequest,
    LeaveResponse,
    MembershipUpdate,
)
from backend.modules.fridges.service import get_locked_user, lock_fridge
from backend.modules.notifications.service import notify_user
from backend.modules.users.schemas import UserRead

LEAVE_REASON = "Выход из холодильника"


def get_fridge_id(user: User) -> int:
    """Проверяет, что пользователь состоит в холодильнике"""
    if user.fridge_id is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь не состоит в холодильнике",
        )
    return user.fridge_id


async def update_membership(
    session: AsyncSession, user_id: int, data: MembershipUpdate
) -> UserRead:
    """Изменяет номер комнаты пользователя"""
    user = await get_locked_user(session, user_id)
    get_fridge_id(user)
    user.room = data.room
    result = UserRead.model_validate(user)
    await session.commit()
    return result


async def get_active_deals(
    session: AsyncSession, user_id: int, fridge_id: int, *, lock: bool = False
) -> list[Deal]:
    """Получает незавершённые сделки пользователя"""
    statement = (
        select(Deal)
        .where(
            Deal.fridge_id == fridge_id,
            Deal.status.in_(["pending", "accepted"]),
            or_(Deal.initiator_id == user_id, Deal.recipient_id == user_id),
        )
        .options(selectinload(Deal.items))
        .order_by(Deal.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update()
    result = await session.scalars(statement)
    return list(result.all())


async def get_active_debts(
    session: AsyncSession, user_id: int, fridge_id: int, *, lock: bool = False
) -> list[Debt]:
    """Получает долги пользователя в обе стороны"""
    statement = (
        select(Debt)
        .where(
            Debt.fridge_id == fridge_id,
            Debt.status == "active",
            or_(Debt.creditor_id == user_id, Debt.debtor_id == user_id),
        )
        .options(selectinload(Debt.returns))
        .order_by(Debt.id)
        .execution_options(populate_existing=True)
    )
    if lock:
        statement = statement.with_for_update()
    result = await session.scalars(statement)
    return list(result.all())


def build_leave_preview(
    fridge_id: int, deals: list[Deal], debts: list[Debt]
) -> LeavePreview:
    """Собирает сделки, долги и заявки на возврат для подтверждения"""
    return LeavePreview(
        fridge_id=fridge_id,
        deals=[DealRead.model_validate(deal) for deal in deals],
        debts=[DebtDetailRead.model_validate(debt) for debt in debts],
    )


async def get_leave_preview(session: AsyncSession, user: User) -> LeavePreview:
    """Показывает последствия выхода без изменения данных"""
    fridge_id = get_fridge_id(user)
    deals = await get_active_deals(session, user.id, fridge_id)
    debts = await get_active_debts(session, user.id, fridge_id)
    return build_leave_preview(fridge_id, deals, debts)


async def release_reservations(
    session: AsyncSession, user_id: int, deals: list[Deal]
) -> int:
    """Снимает резервы отменяемых сделок и скрывает продукты участника"""
    reservations: dict[int, Decimal] = defaultdict(Decimal)
    for deal in deals:
        if deal.status == "accepted":
            for item in deal.items:
                reservations[item.product_id] += item.quantity

    statement = (
        select(Product)
        .where(or_(Product.owner_id == user_id, Product.id.in_(reservations.keys())))
        .order_by(Product.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    result = await session.scalars(statement)
    products = {product.id: product for product in result}

    for product_id, quantity in reservations.items():
        product = products.get(product_id)
        if product is None or product.reserved_quantity < quantity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Обнаружено несоответствие резервов продуктов",
            )
        product.reserved_quantity -= quantity

    hidden_products = 0
    for product in products.values():
        if product.owner_id != user_id:
            continue
        if product.reserved_quantity != 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="У пользователя остались необработанные резервы",
            )
        if product.visibility == "public":
            product.visibility = "private"
            hidden_products += 1
    return hidden_products


def annul_debts(debts: list[Debt]) -> None:
    """Аннулирует долги и отменяет ожидающие заявки на возврат"""
    now = datetime.now(UTC)
    for debt in debts:
        debt.status = "annulled"
        debt.closed_at = now
        debt.close_reason = LEAVE_REASON
        for request in debt.returns:
            if request.status == "pending":
                request.status = "cancelled"
                request.resolved_at = now


async def leave_fridge(
    session: AsyncSession, user: User, data: LeaveRequest
) -> LeaveResponse:
    """Проверяет последствия выхода и сохраняет изменения одной транзакцией"""
    if not data.confirm:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Необходимо подтвердить выход",
        )

    fridge_id = get_fridge_id(user)
    await lock_fridge(session, fridge_id)

    deals = await get_active_deals(session, user.id, fridge_id, lock=True)
    user = await get_locked_user(session, user.id)
    if user.fridge_id != fridge_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Принадлежность холодильнику изменилась",
        )

    debts = await get_active_debts(session, user.id, fridge_id, lock=True)
    if build_leave_preview(fridge_id, deals, debts) != data.preview:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Сделки или долги изменились. Проверьте последствия выхода ещё раз",
        )

    hidden_products = await release_reservations(session, user.id, deals)
    for deal in deals:
        deal.status = "cancelled"
        deal.close_reason = LEAVE_REASON
        recipient_id = (
            deal.recipient_id if deal.initiator_id == user.id else deal.initiator_id
        )
        await notify_user(
            session,
            recipient_id,
            "deal.cancelled",
            deal.id,
            f"Сделка №{deal.id} отменена. Другой участник вышел из холодильника.",
        )

    annul_debts(debts)
    for debt in debts:
        recipient_id = debt.creditor_id if debt.debtor_id == user.id else debt.debtor_id
        await notify_user(
            session,
            recipient_id,
            "debt.annulled",
            debt.id,
            f"Долг №{debt.id} аннулирован. Другой участник вышел из холодильника.",
        )

    user.fridge_id = None
    user.room = None
    await session.commit()
    return LeaveResponse(
        message="Вы успешно вышли из холодильника",
        cancelled_deals=len(deals),
        annulled_debts=len(debts),
        hidden_products=hidden_products,
    )
