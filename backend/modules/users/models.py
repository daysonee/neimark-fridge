from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, func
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
        lazy="raise",
    )
