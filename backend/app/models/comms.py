"""CommsEvent ORM model: one row per outbound/inbound call or SMS leg.

Message bodies are intentionally not stored here; they live on ``activities.note``.
"""

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utc_now
from app.db.base import Base


class CommsEvent(Base):
    """Provider-neutral record of a call or SMS tied to a claim."""

    __tablename__ = "comms_events"
    __table_args__ = (
        CheckConstraint("channel IN ('voice', 'sms')", name="ck_comms_events_channel"),
        CheckConstraint("direction IN ('out', 'in')", name="ck_comms_events_direction"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    activity_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("activities.id", ondelete="SET NULL"), nullable=True
    )
    channel: Mapped[str] = mapped_column(String(8), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    e164_from: Mapped[str] = mapped_column(String(20), nullable=False)
    e164_to: Mapped[str] = mapped_column(String(20), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_sid: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
