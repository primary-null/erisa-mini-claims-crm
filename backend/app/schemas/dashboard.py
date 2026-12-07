"""Pydantic schemas for recovery dashboard aggregations."""

from datetime import date

from pydantic import BaseModel


class RecoveryMonthBucket(BaseModel):
    """Monthly recovered cash bucket (integer cents)."""

    month: str
    amount_cents: int
    payment_count: int


class RecoveryHospitalBucket(BaseModel):
    """Hospital recovery aggregation (integer cents)."""

    account_id: str
    hospital_name: str
    amount_cents: int
    payment_count: int
    remaining_owed_cents: int = 0


class RecoveryPayerBucket(BaseModel):
    """Payer recovery aggregation including Unknown Payer (integer cents)."""

    payer_id: int | None
    payer_name: str
    is_unknown: bool
    amount_cents: int
    payment_count: int
    remaining_owed_cents: int = 0


class UnmatchedPaymentItem(BaseModel):
    """Quarantined orphan payment awaiting claim arrival."""

    id: int
    account_id: str
    raw_claim_number: str
    normalized_claim_number: str
    payment_date: date
    amount_cents: int  # signed: a held reversal stays negative
    reference_normalized: str
    # Import hold flags that explain why the row is held. Empty means the row is
    # waiting only for a matching claim.
    data_quality_flags: list[str] = []


class UnmatchedQuarantineSummary(BaseModel):
    """Separate quarantine summary for unmatched payments."""

    count: int
    # Headline: sum of ABSOLUTE held amounts, so a held reversal never shrinks it.
    total_amount_cents: int
    # Held reversals (NEGATIVE_PAYMENT), reported as a positive magnitude.
    held_reversal_count: int = 0
    held_reversal_cents: int = 0
    items: list[UnmatchedPaymentItem]


class DashboardRecoveryOut(BaseModel):
    """Recovery dashboard response (all monetary amounts in integer cents)."""

    month: str
    total_matched_recovered_cents: int
    this_month_recovered_cents: int
    total_matched_payment_count: int
    open_remaining_owed_cents: int
    recovery_over_time: list[RecoveryMonthBucket]
    by_hospital: list[RecoveryHospitalBucket]
    by_payer: list[RecoveryPayerBucket]
    unmatched_quarantine: UnmatchedQuarantineSummary
