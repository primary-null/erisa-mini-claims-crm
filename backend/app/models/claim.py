"""Claim ORM model."""

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Integer, JSON, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utc_now
from app.db.base import Base


class Claim(Base):
    """Denied or underpaid healthcare claim tracked for ERISA recovery."""

    __tablename__ = "claims"
    __table_args__ = (
        UniqueConstraint(
            "account_id",
            "normalized_claim_number",
            name="uq_claims_account_norm_claim",
        ),
        Index("ix_claims_status_deadline", "status", "appeal_deadline"),
        Index("ix_claims_account_status", "account_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    account_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    raw_claim_number: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_claim_number: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    patient_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    payer_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("payers.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    date_of_service: Mapped[date | None] = mapped_column(Date, nullable=True)
    billed_amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    denial_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    denial_received_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    appeal_deadline: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    denial_reason: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    next_follow_up: Mapped[date | None] = mapped_column(Date, nullable=True)

    source_created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    data_quality_flags: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list)
    # Optimistic-concurrency counter; bumped by manual status transitions and claim CSV updates.
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default=text("0")
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utc_now, onupdate=utc_now
    )

    account = relationship("Account", back_populates="claims")
    payer = relationship("Payer", back_populates="claims")
    payments = relationship("Payment", back_populates="claim", order_by="Payment.payment_date.desc()")
    activities = relationship(
        "Activity",
        back_populates="claim",
        order_by="Activity.activity_date.desc(), Activity.id.desc()",
    )
    status_history = relationship(
        "ClaimStatusHistory",
        back_populates="claim",
        order_by="ClaimStatusHistory.changed_at.desc(), ClaimStatusHistory.id.desc()",
    )
