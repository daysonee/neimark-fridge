from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


class Product(Base):
    """Партия продукта конкретного пользователя"""

    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "quantity >= 0",
            name="ck_products_quantity_positive",
        ),
        CheckConstraint(
            "reserved_quantity >= 0 AND reserved_quantity <= quantity",
            name="ck_products_reserved_quantity",
        ),
        CheckConstraint(
            "unit IN ('g', 'ml', 'pcs')",
            name="ck_products_unit",
        ),
        CheckConstraint(
            "visibility IN ('private', 'public')",
            name="ck_products_visibility",
        ),
        CheckConstraint(
            "unit != 'pcs' OR "
            "(quantity = trunc(quantity) AND "
            "reserved_quantity = trunc(reserved_quantity))",
            name="ck_products_whole_pieces",
        ),
        CheckConstraint(
            "expiry_source IN ('user', 'recognized', 'estimated', 'none')",
            name="ck_products_expiry_source",
        ),
        CheckConstraint(
            "(expires_on IS NULL) = (expiry_source = 'none')",
            name="ck_products_expiry_consistency",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    owner_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str | None] = mapped_column(String(50))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    reserved_quantity: Mapped[Decimal] = mapped_column(
        Numeric(14, 3), default=Decimal("0"), server_default="0"
    )
    unit: Mapped[str] = mapped_column(String(10))
    visibility: Mapped[str] = mapped_column(
        String(10),
        default="private",
        server_default="private",
    )
    expires_on: Mapped[date | None] = mapped_column(Date)
    expiry_source: Mapped[str] = mapped_column(
        String(20), default="none", server_default="none"
    )

    barcode: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )

    @property
    def available_quantity(self) -> Decimal:
        """Возвращает доступный для расходования остаток"""
        return self.quantity - self.reserved_quantity
