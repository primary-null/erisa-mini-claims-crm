"""Single-row desk software plan (demo upgrade, not billing)."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

PLAN_DESK = "desk"
PLAN_RECOVERY = "recovery"
PLAN_LABELS = {
    PLAN_DESK: "Desk",
    PLAN_RECOVERY: "Recovery",
}


class DeskPolicy(Base):
    """One row: which product surface this local CRM is on."""

    __tablename__ = "desk_policy"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plan: Mapped[str] = mapped_column(String(32), nullable=False, default=PLAN_DESK)
    upgraded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
