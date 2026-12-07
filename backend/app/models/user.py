"""User ORM model."""

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utc_now
from app.db.base import Base


class User(Base):
    """CRM analyst or administrator account."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="analyst")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    # Default split-desk pairing {"left": surface, "right": surface} or NULL.
    desk_layout: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
    # In-app guide progress {"tour": ..., "seen": [area, ...]} or NULL (never started).
    guide: Mapped[dict | None] = mapped_column(JSON, nullable=True, default=None)
