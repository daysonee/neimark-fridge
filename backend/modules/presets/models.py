from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base


class Preset(Base):
    """Продуктовый набор пользователя"""

    __tablename__ = "presets"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )
    items: Mapped[list[PresetItem]] = relationship(
        back_populates="preset",
        cascade="all, delete-orphan",
        order_by="PresetItem.id",
        lazy="raise",
    )


class PresetItem(Base):
    """Позиция продуктового набора"""

    __tablename__ = "preset_items"

    __table_args__ = (
        CheckConstraint(
            "quantity > 0",
            name="ck_preset_items_quantity",
        ),
        CheckConstraint(
            "unit IN ('g', 'ml', 'pcs')",
            name="ck_preset_items_unit",
        ),
        CheckConstraint(
            "unit != 'pcs' OR quantity = trunc(quantity)",
            name="ck_preset_items_whole_pieces",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    preset_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("presets.id", ondelete="CASCADE"),
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100))
    quantity: Mapped[Decimal] = mapped_column(Numeric(14, 3))
    unit: Mapped[str] = mapped_column(String(10))
    category: Mapped[str | None] = mapped_column(String(50))
    barcode: Mapped[str | None] = mapped_column(String(32))
    preset: Mapped[Preset] = relationship(back_populates="items")
