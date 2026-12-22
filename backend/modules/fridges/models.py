from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.core.database import Base

if TYPE_CHECKING:
    from backend.modules.users.models import User


class Fridge(Base):
    """Модель общего холодильника."""

    __tablename__ = "fridges"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    creator_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey(
            "users.id", name="fk_fridge_creator", use_alter=True, ondelete="SET NULL"
        ),
    )
    name: Mapped[str] = mapped_column(String(100))
    invite_code: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    members: Mapped[list["User"]] = relationship(
        back_populates="fridge", foreign_keys="User.fridge_id", lazy="raise"
    )
