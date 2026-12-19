from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base


class Deal(Base):
    """Сделка между участниками холодильника"""

    __tablename__ = "deals"
    __table_args__ = (
        CheckConstraint(
            "initiator_id != recipient_id",
            name="ck_deals_different_users",
        ),
        CheckConstraint(
            "deal_type IN ('gift', 'swap', 'loan')",
            name="ck_deals_type",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'completed', 'rejected', 'cancelled')",
            name="ck_deals_status",
        ),
        CheckConstraint(
            "deal_type = 'loan' OR due_date IS NULL",
            name="ck_deals_due_date",
        ),
        CheckConstraint(
            "status != 'completed' OR (initiator_confirmed AND recipient_confirmed)",
            name="ck_deals_completed_confirmations",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    fridge_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("fridges.id"),
        index=True,
    )
    initiator_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    recipient_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    deal_type: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(
        String(16),
        default="pending",
        server_default="pending",
    )
    initiator_confirmed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
    )
    recipient_confirmed: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
    )
    due_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    close_reason: Mapped[str | None] = mapped_column(String(100))
    items: Mapped[list[DealItem]] = relationship(
        back_populates="deal",
        cascade="all, delete-orphan",
        order_by="DealItem.id",
        lazy="raise",
    )


class DealItem(Base):
    """Продукт и направление передачи в рамках сделки"""

    __tablename__ = "deal_items"
    __table_args__ = (
        CheckConstraint(
            "sender_id != receiver_id",
            name="ck_deal_items_different_users",
        ),
        CheckConstraint(
            "quantity > 0",
            name="ck_deal_items_quantity",
        ),
        CheckConstraint(
            "unit IN ('g', 'ml', 'pcs')",
            name="ck_deal_items_unit",
        ),
        CheckConstraint(
            "unit != 'pcs' OR quantity = trunc(quantity)",
            name="ck_deal_items_whole_pieces",
        ),
        UniqueConstraint(
            "deal_id",
            "product_id",
            name="uq_deal_items_product",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    deal_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("deals.id", ondelete="CASCADE"),
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
        index=True,
    )
    sender_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    receiver_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    product_name: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit: Mapped[str] = mapped_column(String(10))
    deal: Mapped[Deal] = relationship(
        back_populates="items",
    )
