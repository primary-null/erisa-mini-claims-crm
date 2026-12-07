"""Payment ORM model."""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.clock import utc_now
from app.db.base import Base


class Payment(Base):
    """Payer remittance record (nullable claim_id for unmatched quarantine)."""

    __tablename__ = "payments"
    __table_args__ = (
        Index("ix_payments_account_norm_claim", "account_id", "normalized_claim_number"),
        Index("ix_payments_date_matched", "payment_date", "is_unmatched"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    claim_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("claims.id", ondelete="SET NULL"), nullable=True, index=True
    )
    account_id: Mapped[str] = mapped_column(String(32), nullable=False)
    raw_claim_number: Mapped[str] = mapped_column(String(64), nullable=False)
    normalized_claim_number: Mapped[str] = mapped_column(String(64), nullable=False)
    payment_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    reference_raw: Mapped[str] = mapped_column(String(128), nullable=False)
    reference_normalized: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    is_unmatched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    import_batch_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    claim = relationship("Claim", back_populates="payments")
