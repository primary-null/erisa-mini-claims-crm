"""Work queue filtering, sorting, and claim detail assembly."""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.account import Account
from app.models.activity import Activity
from app.models.claim import Claim
from app.models.history import ClaimStatusHistory
from app.models.payer import Payer
from app.models.payment import Payment
from app.models.pin import ClaimPin
from app.schemas.activity import ActivityOut, ActivityRevisionOut
from app.schemas.claim import (
    AccountSummaryOut,
    ClaimDetailOut,
    ClaimListResponse,
    ClaimStatusHistoryOut,
    ClaimWorkItemOut,
    PayerSummaryOut,
    PaymentOut,
    QueueFacetAccountOut,
    QueueFacetPayerOut,
    WorkQueueSummaryOut,
)
from app.services.normalization import deadline_applies, merge_claim_flags


def _paid_totals_by_claim(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(Payment.claim_id, func.coalesce(func.sum(Payment.amount_cents), 0))
        .where(Payment.claim_id.is_not(None), Payment.is_unmatched.is_(False))
        .group_by(Payment.claim_id)
    ).all()
    return {int(claim_id): int(total) for claim_id, total in rows if claim_id is not None}


def _claim_views(
    *,
    status: str,
    paid_cents: int,
    remaining_cents: int,
    days_until: int | None,
    flags: list[str],
) -> set[str]:
    is_paid_closed = status == "Paid" and paid_cents > 0 and remaining_cents == 0
    # Net cash goes negative after a reversal; that is no more "paid" than $0.00.
    is_paid_without_cash = status == "Paid" and paid_cents <= 0
    is_denied_final = status == "Denied - Final"
    views: set[str] = set()
    if not (is_denied_final or is_paid_closed or is_paid_without_cash):
        if days_until is not None and days_until < 0 and deadline_applies(status):
            views.add("expired")
        else:
            views.add("today")
    if flags:
        views.add("exceptions")
    if is_denied_final or is_paid_closed:
        views.add("closed")
    return views


def _today_sort_key(item: ClaimWorkItemOut) -> tuple[int, int, int, int]:
    days = item.days_until_deadline
    if not deadline_applies(item.status):
        # The appeal is filed, so its filing deadline is met: rank by money still owed,
        # after every claim whose deadline still matters.
        return (3, 0, -item.remaining_owed_cents, item.id)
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
    user_id: int | None = None,
    pinned_only: bool = False,
    page: int = 1,
    page_size: int = 25,
) -> ClaimListResponse:
    """Query, filter, sort, and paginate claims for the requested queue view."""
    stmt = (
        select(Claim, Account, Payer)
        .join(Account, Claim.account_id == Account.id)
        .outerjoin(Payer, Claim.payer_id == Payer.id)
    )

    paid_map = _paid_totals_by_claim(db)
    rows = db.execute(stmt).all()
    pinned_ids = (
        set(db.scalars(select(ClaimPin.claim_id).where(ClaimPin.user_id == user_id)))
        if user_id is not None
        else set()
    )

    search_term = q.strip().lower() if q and q.strip() else None
    matched_items: list[ClaimWorkItemOut] = []
    catalog_items: list[ClaimWorkItemOut] = []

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

        item = ClaimWorkItemOut(
                id=claim.id,
                account_id=claim.account_id,
                hospital_name=account.hospital_name,
                raw_claim_number=claim.raw_claim_number,
                normalized_claim_number=claim.normalized_claim_number,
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
                version=claim.version,
                pinned=claim.id in pinned_ids,
        )
        catalog_items.append(item)

        if pinned_only and not item.pinned:
            continue
        if account_id and claim.account_id != account_id.strip():
            continue
        if payer_id is not None and claim.payer_id != payer_id:
            continue
        if status_filter and claim.status != status_filter.strip():
            continue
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

        if view not in _claim_views(
            status=claim.status,
            paid_cents=paid_cents,
            remaining_cents=remaining_cents,
            days_until=days_until,
            flags=effective_flags,
        ):
            continue

        matched_items.append(item)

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

    view_counts = {"today": 0, "exceptions": 0, "expired": 0, "closed": 0}
    critical_14d = 0
    needs_date_check = 0
    open_balance_cents = 0
    for item in catalog_items:
        membership = _claim_views(
            status=item.status,
            paid_cents=item.paid_amount_cents,
            remaining_cents=item.remaining_owed_cents,
            days_until=item.days_until_deadline,
            flags=item.data_quality_flags,
        )
        for name in membership:
            view_counts[name] += 1
        if "today" in membership:
            open_balance_cents += item.remaining_owed_cents
            if (
                deadline_applies(item.status)
                and item.days_until_deadline is not None
                and 0 <= item.days_until_deadline <= 14
            ):
                critical_14d += 1
        if "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in item.data_quality_flags:
            needs_date_check += 1

    account_facets = [
        QueueFacetAccountOut(id=a.id, hospital_name=a.hospital_name)
        for a in db.scalars(select(Account).order_by(Account.hospital_name)).all()
    ]
    payer_facets = [
        QueueFacetPayerOut(id=p.id, name=p.name)
        for p in db.scalars(select(Payer).order_by(Payer.name)).all()
    ]

    return ClaimListResponse(
        items=matched_items[start:end],
        total=total,
        page=page,
        page_size=page_size,
        view=view,
        pinned_count=len(pinned_ids),
        summary=WorkQueueSummaryOut(
            critical_14d_count=critical_14d,
            needs_date_check_count=needs_date_check,
            open_balance_cents=open_balance_cents,
            data_alerts_count=view_counts["exceptions"],
            view_counts=view_counts,
        ),
        accounts=account_facets,
        payers=payer_facets,
    )


def get_claim_detail(
    db: Session, claim_id: int, *, today: date, user_id: int | None = None
) -> ClaimDetailOut | None:
    """Load full claim details including matched payments, activities, and status history."""
    claim = db.scalar(
        select(Claim)
        .options(
            selectinload(Claim.account),
            selectinload(Claim.payer),
            selectinload(Claim.payments),
            selectinload(Claim.activities).selectinload(Activity.revisions),
            selectinload(Claim.status_history).selectinload(ClaimStatusHistory.changed_by_user),
        )
        .where(Claim.id == claim_id)
    )
    if claim is None:
        return None

    pinned = user_id is not None and db.scalar(
        select(ClaimPin.id).where(ClaimPin.user_id == user_id, ClaimPin.claim_id == claim_id)
    ) is not None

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
        version=claim.version,
        pinned=pinned,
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
        status_history=[
            ClaimStatusHistoryOut(
                id=h.id,
                changed_by_user_id=h.changed_by_user_id,
                changed_by_name=(
                    h.changed_by_user.full_name
                    if h.changed_by_user is not None
                    else ("CSV Import" if h.source == "import" else None)
                ),
                previous_status=h.previous_status,
                new_status=h.new_status,
                reason=h.reason,
                source=h.source,
                changed_at=h.changed_at,
            )
            for h in status_history
        ],
    )
