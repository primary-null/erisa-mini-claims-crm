"""Activity and ActivityRevision ORM models."""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utc_now
from app.db.base import Base


class Activity(Base):
    """Analyst outreach activity or note attached to a claim."""

    __tablename__ = "activities"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("claims.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    author_name: Mapped[str] = mapped_column(String(255), nullable=False)
    activity_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    source_fingerprint: Mapped[str | None] = mapped_column(
        String(64), unique=True, nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    claim = relationship("Claim", back_populates="activities")
    revisions = relationship(
        "ActivityRevision",
        back_populates="activity",
        order_by="ActivityRevision.edited_at.desc(), ActivityRevision.id.desc()",
        cascade="all, delete-orphan",
    )


class ActivityRevision(Base):
    """Immutable revision trail for edits to claim activities."""

    __tablename__ = "activity_revisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    activity_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("activities.id", ondelete="CASCADE"), nullable=False, index=True
    )
    edited_by_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    previous_type: Mapped[str] = mapped_column(String(32), nullable=False)
    new_type: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_note: Mapped[str] = mapped_column(Text, nullable=False)
    new_note: Mapped[str] = mapped_column(Text, nullable=False)
    previous_activity_date: Mapped[date] = mapped_column(Date, nullable=False)
    new_activity_date: Mapped[date] = mapped_column(Date, nullable=False)
    edit_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    edited_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    activity = relationship("Activity", back_populates="revisions")
