import asyncio
from decimal import Decimal
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from backend.models import Deal, DealItem, Debt, DebtReturn, Product, User
from backend.modules.fridges.membership import (
    annul_debts,
    leave_fridge,
    release_reservations,
)
from backend.modules.fridges.schemas import LeavePreview, LeaveRequest


def test_leave_requires_confirmation() -> None:
    """Проверяет, что без подтверждения пользователь остаётся в холодильнике"""

    session = AsyncMock(spec=AsyncSession)
    user = User(id=1, fridge_id=1)
    preview = LeavePreview(fridge_id=1, deals=[], debts=[])
    data = LeaveRequest(confirm=False, preview=preview)

    with pytest.raises(HTTPException) as error:
        asyncio.run(leave_fridge(session, user, data))

    assert error.value.status_code == 422
    assert user.fridge_id == 1
    session.commit.assert_not_awaited()


def test_release_reservations() -> None:
    """Проверяет сохранение резерва другой сделки и приватность продуктов"""

    session = AsyncMock(spec=AsyncSession)
    own = Product(id=1, owner_id=1, reserved_quantity=Decimal(2), visibility="public")
    other = Product(id=2, owner_id=2, reserved_quantity=Decimal(5), visibility="public")
    session.scalars.return_value = [own, other]
    deal = Deal(
        status="accepted",
        items=[
            DealItem(product_id=1, quantity=Decimal(2)),
            DealItem(product_id=2, quantity=Decimal(3)),
        ],
    )

    hidden = asyncio.run(release_reservations(session, 1, [deal]))

    assert hidden == 1
    assert own.reserved_quantity == 0
    assert own.visibility == "private"
    assert other.reserved_quantity == 2
    assert other.visibility == "public"


def test_annul_debts() -> None:
    """Проверяет аннулирование долга с частичным возвратом"""

    pending = DebtReturn(status="pending")
    confirmed = DebtReturn(status="confirmed")
    debt = Debt(remaining_quantity=Decimal(3), returns=[pending, confirmed])

    annul_debts([debt])

    assert debt.status == "annulled"
    assert debt.close_reason == "Выход из холодильника"
    assert debt.remaining_quantity == 3
    assert debt.closed_at is not None
    assert pending.status == "cancelled"
    assert pending.resolved_at == debt.closed_at
    assert confirmed.status == "confirmed"
