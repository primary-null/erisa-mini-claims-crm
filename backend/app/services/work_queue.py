"""Work queue filtering, sorting, and claim detail assembly."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.account import Account
from app.models.activity import Activity
from app.models.claim import Claim
from app.models.payer import Payer
from app.models.payment import Payment
from app.schemas.activity import ActivityOut, ActivityRevisionOut
from app.schemas.claim import (
    AccountSummaryOut,
    ClaimDetailOut,
    ClaimListResponse,
    ClaimStatusHistoryOut,
    ClaimWorkItemOut,
    PayerSummaryOut,
    PaymentOut,
)
from app.services.normalization import merge_claim_flags


def _paid_totals_by_claim(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(Payment.claim_id, func.coalesce(func.sum(Payment.amount_cents), 0))
        .where(Payment.claim_id.is_not(None), Payment.is_unmatched.is_(False))
        .group_by(Payment.claim_id)
    ).all()
    return {int(claim_id): int(total) for claim_id, total in rows if claim_id is not None}


def _today_sort_key(item: ClaimWorkItemOut) -> tuple[int, int, int, int]:
    days = item.days_until_deadline
    if days is not None and 0 <= days <= 30:
        return (0, days, -item.remaining_owed_cents, item.id)
    if days is None:
        return (1, 0, -item.remaining_owed_cents, item.id)
    return (2, days, -item.remaining_owed_cents, item.id)


def query_work_queue(
    db: Session,
    *,
    today: date,
    view: str = "today",
    account_id: str | None = None,
    payer_id: int | None = None,
    status_filter: str | None = None,
    q: str | None = None,
    has_flags: bool | None = None,
    page: int = 1,
    page_size: int = 25,
) -> ClaimListResponse:
    """Query, filter, sort, and paginate claims for the requested queue view."""
    stmt = (
        select(Claim, Account, Payer)
        .join(Account, Claim.account_id == Account.id)
        .outerjoin(Payer, Claim.payer_id == Payer.id)
    )
    if account_id:
        stmt = stmt.where(Claim.account_id == account_id.strip())
    if payer_id is not None:
        stmt = stmt.where(Claim.payer_id == payer_id)
    if status_filter:
        stmt = stmt.where(Claim.status == status_filter.strip())

    paid_map = _paid_totals_by_claim(db)
    rows = db.execute(stmt).all()

    search_term = q.strip().lower() if q and q.strip() else None
    matched_items: list[ClaimWorkItemOut] = []

    for claim, account, payer in rows:
        paid_cents = paid_map.get(claim.id, 0)
        remaining_cents = max(0, claim.expected_amount_cents - paid_cents)
        days_until = (
            (claim.appeal_deadline - today).days if claim.appeal_deadline is not None else None
        )
        effective_flags = merge_claim_flags(
            claim.data_quality_flags,
            status=claim.status,
            expected_amount_cents=claim.expected_amount_cents,
            matched_paid_cents=paid_cents,
        )
        payer_name = payer.name if payer is not None else "Unknown Payer"

        if has_flags is True and not effective_flags:
            continue
        if has_flags is False and effective_flags:
            continue

        if search_term:
            haystack = " ".join(
                [
                    claim.account_id,
                    account.hospital_name,
                    claim.raw_claim_number,
                    claim.normalized_claim_number,
                    payer_name,
                    claim.denial_reason,
                ]
            ).lower()
            if search_term not in haystack:
                continue

        is_paid_verified = claim.status == "Paid" and paid_cents > 0
        is_paid_without_cash = claim.status == "Paid" and paid_cents == 0
        is_denied_final = claim.status == "Denied - Final"

        if view == "today":
            if is_denied_final or is_paid_verified or is_paid_without_cash:
                continue
            if days_until is not None and days_until < 0:
                continue
        elif view == "exceptions":
            if not effective_flags:
                continue
        elif view == "expired":
            if is_denied_final or is_paid_verified or is_paid_without_cash:
                continue
            if days_until is None or days_until >= 0:
                continue
        elif view == "closed":
            if not (is_denied_final or is_paid_verified):
                continue

        matched_items.append(
            ClaimWorkItemOut(
                id=claim.id,
                account_id=claim.account_id,
                hospital_name=account.hospital_name,
                raw_claim_number=claim.raw_claim_number,
                normalized_claim_number=claim.normalized_claim_number,
                patient_ref=claim.patient_ref,
                payer_id=claim.payer_id,
                payer_name=payer_name,
                date_of_service=claim.date_of_service,
                billed_amount_cents=claim.billed_amount_cents,
                expected_amount_cents=claim.expected_amount_cents,
                paid_amount_cents=paid_cents,
                remaining_owed_cents=remaining_cents,
                denial_date=claim.denial_date,
                denial_received_date=claim.denial_received_date,
                appeal_deadline=claim.appeal_deadline,
                days_until_deadline=days_until,
                denial_reason=claim.denial_reason,
                status=claim.status,
                next_follow_up=claim.next_follow_up,
                data_quality_flags=effective_flags,
                source_created_at=claim.source_created_at,
            )
        )

    if view == "today":
        matched_items.sort(key=_today_sort_key)
    elif view == "expired":
        matched_items.sort(
            key=lambda x: (
                x.days_until_deadline if x.days_until_deadline is not None else 0,
                -x.remaining_owed_cents,
                x.id,
            )
        )
    elif view == "exceptions":
        matched_items.sort(key=lambda x: (-x.remaining_owed_cents, x.id))
    else:
        matched_items.sort(key=lambda x: (-x.paid_amount_cents, -x.expected_amount_cents, x.id))

    total = len(matched_items)
    start = (page - 1) * page_size
    end = start + page_size
    return ClaimListResponse(
        items=matched_items[start:end],
        total=total,
        page=page,
        page_size=page_size,
        view=view,
    )


def get_claim_detail(db: Session, claim_id: int, *, today: date) -> ClaimDetailOut | None:
    """Load full claim details including matched payments, activities, and status history."""
    claim = db.scalar(
        select(Claim)
        .options(
            selectinload(Claim.account),
            selectinload(Claim.payer),
            selectinload(Claim.payments),
            selectinload(Claim.activities).selectinload(Activity.revisions),
            selectinload(Claim.status_history),
        )
        .where(Claim.id == claim_id)
    )
    if claim is None:
        return None

    matched_payments = sorted(
        [p for p in claim.payments if not p.is_unmatched],
        key=lambda p: (p.payment_date, p.id),
    )
    paid_cents = sum(p.amount_cents for p in matched_payments)
    activities = sorted(claim.activities, key=lambda a: (a.activity_date, a.id))
    status_history = sorted(
        claim.status_history, key=lambda h: (h.changed_at, h.id), reverse=True
    )
    remaining_cents = max(0, claim.expected_amount_cents - paid_cents)
    days_until = (
        (claim.appeal_deadline - today).days if claim.appeal_deadline is not None else None
    )
    effective_flags = merge_claim_flags(
        claim.data_quality_flags,
        status=claim.status,
        expected_amount_cents=claim.expected_amount_cents,
        matched_paid_cents=paid_cents,
    )

    return ClaimDetailOut(
        id=claim.id,
        account_id=claim.account_id,
        account=AccountSummaryOut.model_validate(claim.account),
        raw_claim_number=claim.raw_claim_number,
        normalized_claim_number=claim.normalized_claim_number,
        patient_ref=claim.patient_ref,
        payer=PayerSummaryOut.model_validate(claim.payer) if claim.payer else None,
        date_of_service=claim.date_of_service,
        billed_amount_cents=claim.billed_amount_cents,
        expected_amount_cents=claim.expected_amount_cents,
        paid_amount_cents=paid_cents,
        remaining_owed_cents=remaining_cents,
        denial_date=claim.denial_date,
        denial_received_date=claim.denial_received_date,
        appeal_deadline=claim.appeal_deadline,
        days_until_deadline=days_until,
        denial_reason=claim.denial_reason,
        status=claim.status,
        next_follow_up=claim.next_follow_up,
        source_created_at=claim.source_created_at,
        data_quality_flags=effective_flags,
        payments=[PaymentOut.model_validate(p) for p in matched_payments],
        activities=[
            ActivityOut(
                id=a.id,
                claim_id=a.claim_id,
                user_id=a.user_id,
                author_name=a.author_name,
                activity_date=a.activity_date,
                type=a.type,
                note=a.note,
                source=a.source,
                created_at=a.created_at,
                updated_at=a.updated_at,
                revisions=[ActivityRevisionOut.model_validate(r) for r in a.revisions],
            )
            for a in activities
        ],
        status_history=[ClaimStatusHistoryOut.model_validate(h) for h in status_history],
    )
