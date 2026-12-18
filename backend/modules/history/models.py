from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


class HistoryEvent(Base):
    """Запись личной истории операций с продуктами"""

    __tablename__ = "history_events"

    __table_args__ = (
        CheckConstraint(
            "quantity_before >= 0 AND quantity_after >= 0",
            name="ck_history_quantities",
        ),
        CheckConstraint(
            "quantity_delta = quantity_after - quantity_before",
            name="ck_history_delta",
        ),
        Index(
            "ix_history_user_created",
            "user_id",
            "created_at",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    product_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("products.id"),
        index=True,
    )
    actor_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    counterparty_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
    )
    event_type: Mapped[str] = mapped_column(String(32))
    product_name: Mapped[str] = mapped_column(String(100))
    unit: Mapped[str] = mapped_column(String(10))
    quantity_before: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    quantity_after: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    quantity_delta: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    comment: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
