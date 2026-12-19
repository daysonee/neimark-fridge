from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base


class Debt(Base):
    """Задолженность за одолженный продукт"""

    __tablename__ = "debts"
    __table_args__ = (
        CheckConstraint(
            "creditor_id != debtor_id",
            name="ck_debts_different_users",
        ),
        CheckConstraint(
            "original_quantity > 0",
            name="ck_debts_original_quantity",
        ),
        CheckConstraint(
            "remaining_quantity >= 0 AND remaining_quantity <= original_quantity",
            name="ck_debts_remaining_quantity",
        ),
        CheckConstraint(
            "unit IN ('g', 'ml', 'pcs')",
            name="ck_debts_unit",
        ),
        CheckConstraint(
            "unit != 'pcs' OR "
            "(original_quantity = trunc(original_quantity) AND "
            "remaining_quantity = trunc(remaining_quantity))",
            name="ck_debts_whole_pieces",
        ),
        CheckConstraint(
            "status IN ('active', 'paid', 'forgiven', 'annulled')",
            name="ck_debts_status",
        ),
        CheckConstraint(
            "status != 'paid' OR remaining_quantity = 0",
            name="ck_debts_paid",
        ),
        CheckConstraint(
            "status != 'active' OR remaining_quantity > 0",
            name="ck_debts_active",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    deal_item_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("deal_items.id"),
        unique=True,
    )
    fridge_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("fridges.id"),
        index=True,
    )
    creditor_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    debtor_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    product_name: Mapped[str] = mapped_column(String(100))
    unit: Mapped[str] = mapped_column(String(10))
    original_quantity: Mapped[Decimal] = mapped_column(
        Numeric(14, 3),
    )
    remaining_quantity: Mapped[Decimal] = mapped_column(
        Numeric(14, 3),
    )
    status: Mapped[str] = mapped_column(
        String(16),
        default="active",
        server_default="active",
    )
    due_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    close_reason: Mapped[str | None] = mapped_column(String(100))
    returns: Mapped[list[DebtReturn]] = relationship(
        back_populates="debt",
        order_by="DebtReturn.id",
        lazy="raise",
    )


class DebtReturn(Base):
    """Заявка на возврат или подтверждённый возврат"""

    __tablename__ = "debt_returns"
    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_debt_returns_quantity",
        ),
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'rejected', 'cancelled')",
            name="ck_debt_returns_status",
        ),
        Index(
            "uq_debt_returns_pending",
            "debt_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        UniqueConstraint(
            "debt_id",
            "operation_id",
            name="uq_debt_returns_operation",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    debt_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("debts.id"),
        index=True,
    )
    operation_id: Mapped[UUID | None] = mapped_column(
        Uuid,
        nullable=True,
    )
    initiated_by: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    status: Mapped[str] = mapped_column(
        String(16),
        default="pending",
        server_default="pending",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    debt: Mapped[Debt] = relationship(
        back_populates="returns",
    )
