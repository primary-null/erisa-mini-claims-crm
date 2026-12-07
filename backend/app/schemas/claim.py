"""Pydantic schemas for work queue, claim detail, and status transitions."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.activity import ActivityOut


ClaimStatusLiteral = Literal["New", "In Review", "Appealed", "Paid", "Denied - Final"]


class AccountSummaryOut(BaseModel):
    """Hospital account summary."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    hospital_name: str
    city: str
    state: str


class PayerSummaryOut(BaseModel):
    """Normalized payer summary."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    is_unknown: bool


class PaymentOut(BaseModel):
    """Claim payment record (money in integer cents)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int | None
    account_id: str
    raw_claim_number: str
    normalized_claim_number: str
    payment_date: date
    amount_cents: int
    reference_raw: str
    reference_normalized: str
    is_unmatched: bool
    # Import hold flags still describing the remittance (see payment_attach).
    data_quality_flags: list[str] = []
    # Set when an analyst dismissed the row as a confirmed duplicate.
    dismissed_at: datetime | None = None
    dismissal_reason: str | None = None
    duplicate_of_payment_id: int | None = None


class ClaimStatusHistoryOut(BaseModel):
    """Claim status change history entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    changed_by_user_id: int | None
    changed_by_name: str | None = None
    previous_status: str | None
    new_status: str
    reason: str | None
    source: str
    changed_at: datetime


class QueueFacetAccountOut(BaseModel):
    """Hospital option for work-queue filters."""

    id: str
    hospital_name: str


class QueueFacetPayerOut(BaseModel):
    """Payer option for work-queue filters."""

    id: int
    name: str


class WorkQueueSummaryOut(BaseModel):
    """Authoritative queue KPIs computed before pagination."""

    critical_14d_count: int
    needs_date_check_count: int
    open_balance_cents: int
    data_alerts_count: int
    view_counts: dict[str, int]


class ClaimWorkItemOut(BaseModel):
    """Single row in the work queue."""

    id: int
    account_id: str
    hospital_name: str
    raw_claim_number: str
    normalized_claim_number: str
    payer_id: int | None
    payer_name: str
    date_of_service: date | None
    billed_amount_cents: int
    expected_amount_cents: int
    paid_amount_cents: int
    remaining_owed_cents: int
    denial_date: date | None
    denial_received_date: date | None
    appeal_deadline: date | None
    days_until_deadline: int | None
    denial_reason: str
    status: str
    next_follow_up: date | None
    data_quality_flags: list[str]
    source_created_at: datetime
    version: int
    pinned: bool = False


class ClaimListResponse(BaseModel):
    """Paginated work queue response."""

    items: list[ClaimWorkItemOut]
    total: int
    page: int
    page_size: int
    view: str
    pinned_count: int = 0
    summary: WorkQueueSummaryOut
    accounts: list[QueueFacetAccountOut]
    payers: list[QueueFacetPayerOut]


class ClaimDetailOut(BaseModel):
    """Full claim detail view including payments, activities, and status history."""

    id: int
    account_id: str
    account: AccountSummaryOut
    raw_claim_number: str
    normalized_claim_number: str
    patient_ref: str
    payer: PayerSummaryOut | None
    date_of_service: date | None
    billed_amount_cents: int
    expected_amount_cents: int
    paid_amount_cents: int
    remaining_owed_cents: int
    denial_date: date | None
    denial_received_date: date | None
    appeal_deadline: date | None
    days_until_deadline: int | None
    denial_reason: str
    status: str
    next_follow_up: date | None
    source_created_at: datetime
    data_quality_flags: list[str]
    version: int
    pinned: bool = False
    payments: list[PaymentOut]
    activities: list[ActivityOut]
    status_history: list[ClaimStatusHistoryOut]


class ClaimPinOut(BaseModel):
    pinned: bool
    claim_id: int


class ClaimStatusUpdateRequest(BaseModel):
    """Status change payload."""

    status: ClaimStatusLiteral
    reason: str | None = Field(default=None, max_length=512)
    confirm_zero_cash: bool = False
    expected_version: int | None = None
