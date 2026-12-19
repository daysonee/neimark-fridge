from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.core.database import Base


class Notification(Base):
    """Уведомление пользователя для доставки через Telegram"""

    __tablename__ = "notifications"

    __table_args__ = (
        CheckConstraint(
            "attempts >= 0",
            name="ck_notifications_attempts",
        ),
        Index(
            "ix_notifications_pending",
            "available_at",
            "id",
            postgresql_where=text("delivered_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )
    event_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[int] = mapped_column(BigInteger)
    message: Mapped[str] = mapped_column(Text)
    deduplication_key: Mapped[str] = mapped_column(
        String(200),
        unique=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    attempts: Mapped[int] = mapped_column(
        Integer,
        server_default="0",
    )
    delivery_token: Mapped[UUID | None] = mapped_column(Uuid)
