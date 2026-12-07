"""Payment ORM model."""

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Index, Integer, JSON, String, text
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
    # Not unique: a same-reference row whose amount, account, claim, or date
    # differs from the first one is kept as a held conflict instead of dropped.
    reference_normalized: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    # Import identity: "<reference>|<content hash>" (or "NOREF|<hash>|<n>" for a blank
    # reference). An identical re-sent row maps to the same key and is skipped. Always set
    # by the CSV importer; NULL only for rows created outside it.
    source_key: Mapped[str | None] = mapped_column(
        String(200), unique=True, nullable=True, index=True
    )
    # The import identity this row had before a later file corrected it. A replay of the
    # original malformed row matches it and is skipped as a duplicate.
    superseded_source_key: Mapped[str | None] = mapped_column(
        String(200), unique=True, nullable=True, index=True
    )
    # Import hold flags (see normalization.PAYMENT_HOLD_FLAGS). A flagged payment is held
    # unmatched and is never auto-reconciled.
    data_quality_flags: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list, server_default=text("'[]'")
    )
    is_unmatched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    # Set when an analyst dismisses a quarantined row as a confirmed duplicate. A dismissed
    # row stays unmatched with no claim, is left out of the quarantine list and totals,
    # and counts nowhere in cash. It is never re-linked or corrected by a later import.
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    dismissed_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    dismissal_reason: Mapped[str | None] = mapped_column(String(512), nullable=True)
    duplicate_of_payment_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("payments.id", ondelete="SET NULL"), nullable=True
    )
    import_batch_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("import_batches.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)

    claim = relationship("Claim", back_populates="payments")
