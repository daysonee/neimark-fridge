from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import HistoryEvent, Product


def add_history_event(
    session: AsyncSession,
    product: Product,
    actor_id: int,
    event_type: str,
    quantity_before: Decimal,
    comment: str | None = None,
    counterparty_id: int | None = None,
    operation_id: UUID | None = None,
    operation_mode: str | None = None,
) -> HistoryEvent:
    """Добавляет событие истории в текущую транзакцию"""
    event = HistoryEvent(
        user_id=product.owner_id,
        product_id=product.id,
        actor_id=actor_id,
        counterparty_id=counterparty_id,
        event_type=event_type,
        product_name=product.name,
        unit=product.unit,
        quantity_before=quantity_before,
        quantity_after=product.quantity,
        quantity_delta=product.quantity - quantity_before,
        comment=comment,
        operation_id=operation_id,
        operation_mode=operation_mode,
    )

    session.add(event)
    return event


async def get_history(
    session: AsyncSession,
    user_id: int,
    product_id: int | None = None,
    event_type: str | None = None,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[HistoryEvent]:
    """Возвращает личную историю пользователя"""
    statement = select(HistoryEvent).where(HistoryEvent.user_id == user_id)

    if product_id is not None:
        statement = statement.where(HistoryEvent.product_id == product_id)
    if event_type is not None:
        statement = statement.where(HistoryEvent.event_type == event_type)
    if search:
        statement = statement.where(
            HistoryEvent.product_name.icontains(search, autoescape=True)
        )
    statement = (
        statement.order_by(HistoryEvent.created_at.desc(), HistoryEvent.id.desc())
        .limit(limit)
        .offset(offset)
    )
    result = await session.scalars(statement)
    return list(result.all())
