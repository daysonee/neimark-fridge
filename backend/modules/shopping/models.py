from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    false,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


class ShoppingItem(Base):
    """Позиция персонального списка покупок"""

    __tablename__ = "shopping_items"
    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_shopping_items_quantity",
        ),
        CheckConstraint(
            "unit IN ('g', 'ml', 'pcs')",
            name="ck_shopping_items_unit",
        ),
        CheckConstraint(
            "unit != 'pcs' OR quantity = trunc(quantity)",
            name="ck_shopping_items_whole_pieces",
        ),
        CheckConstraint(
            "source IN ('manual', 'recipe', 'debt', "
            "'recommendation', 'product', 'preset')",
            name="ck_shopping_items_source",
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit: Mapped[str] = mapped_column(String(10))
    category: Mapped[str | None] = mapped_column(String(50))
    purchased: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=false(),
    )
    source: Mapped[str] = mapped_column(
        String(20),
        default="manual",
        server_default="manual",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
