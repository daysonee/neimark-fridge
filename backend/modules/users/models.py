from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base

if TYPE_CHECKING:
    from backend.modules.fridges.models import Fridge


class User(Base):
    """Модель пользователя приложения"""

    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    name: Mapped[str] = mapped_column(String(128))
    username: Mapped[str | None] = mapped_column(String(64))
    room: Mapped[str | None] = mapped_column(String(20))
    fridge_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("fridges.id"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    fridge: Mapped["Fridge | None"] = relationship(
        back_populates="members",
        foreign_keys=[fridge_id],
        lazy="raise",
    )


class UserSettings(Base):
    """Персональные настройки пользователя"""

    __tablename__ = "user_settings"
    __table_args__ = (
        CheckConstraint(
            "default_visibility IN ('private', 'public')",
            name="ck_user_settings_default_visibility",
        ),
        CheckConstraint(
            "default_expiry_days BETWEEN 1 AND 365",
            name="ck_user_settings_default_expiry_days",
        ),
        CheckConstraint("servings BETWEEN 1 AND 6", name="ck_user_settings_servings"),
        CheckConstraint(
            "max_cooking_minutes BETWEEN 5 AND 180",
            name="ck_user_settings_max_cooking_minutes",
        ),
        CheckConstraint(
            "expiry_notification_days BETWEEN 0 AND 30",
            name="ck_user_settings_expiry_notification_days",
        ),
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    default_visibility: Mapped[str] = mapped_column(
        String(10), server_default="private"
    )
    default_expiry_days: Mapped[int | None] = mapped_column(Integer)
    allow_neighbor_products: Mapped[bool] = mapped_column(
        Boolean, server_default="false"
    )
    allow_extra_purchases: Mapped[bool] = mapped_column(Boolean, server_default="false")
    prioritize_expiring: Mapped[bool] = mapped_column(Boolean, server_default="true")
    servings: Mapped[int] = mapped_column(Integer, server_default="1")
    max_cooking_minutes: Mapped[int] = mapped_column(Integer, server_default="60")
    notify_expiry: Mapped[bool] = mapped_column(Boolean, server_default="true")
    notify_deals: Mapped[bool] = mapped_column(Boolean, server_default="true")
    notify_debt_returns: Mapped[bool] = mapped_column(Boolean, server_default="true")
    expiry_notification_days: Mapped[int] = mapped_column(Integer, server_default="2")
