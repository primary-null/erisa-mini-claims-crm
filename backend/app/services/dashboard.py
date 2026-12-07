"""Exact-cent recovery dashboard aggregations."""

from collections import defaultdict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.account import Account
from app.models.claim import Claim
from app.models.payer import Payer
from app.models.payment import Payment
from app.schemas.dashboard import (
    DashboardRecoveryOut,
    RecoveryHospitalBucket,
    RecoveryMonthBucket,
    RecoveryPayerBucket,
    UnmatchedPaymentItem,
    UnmatchedQuarantineSummary,
)


def compute_recovery_dashboard(
    db: Session, *, month: str | None, calendar_month: str
) -> DashboardRecoveryOut:
    """Aggregate matched payments by month, hospital, and payer (LEFT JOIN payers)."""
    matched_rows = db.execute(
        select(Payment, Claim, Account, Payer)
        .join(Claim, Payment.claim_id == Claim.id)
        .join(Account, Claim.account_id == Account.id)
        .outerjoin(Payer, Claim.payer_id == Payer.id)
        .where(Payment.is_unmatched.is_(False), Payment.claim_id.is_not(None))
    ).all()

    total_matched_cents = 0
    this_month_cents = 0
    total_count = 0
    kpi_month = month or calendar_month

    month_totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    hospital_totals: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    payer_totals: dict[tuple[int | None, str, bool], list[int]] = defaultdict(lambda: [0, 0])

    def payer_bucket_key(payer: Payer | None) -> tuple[int | None, str, bool]:
        if payer is None or payer.is_unknown:
            return (None, "Unknown Payer", True)
        return (payer.id, payer.name, False)

    for payment, _claim, account, payer in matched_rows:
        amt = int(payment.amount_cents)
        pm_key = payment.payment_date.strftime("%Y-%m")
        month_totals[pm_key][0] += amt
        month_totals[pm_key][1] += 1
        if pm_key == kpi_month:
            this_month_cents += amt

        if month is not None and pm_key != month:
            continue

        total_matched_cents += amt
        total_count += 1
        h_key = (account.id, account.hospital_name)
        hospital_totals[h_key][0] += amt
        hospital_totals[h_key][1] += 1
        p_key = payer_bucket_key(payer)
        payer_totals[p_key][0] += amt
        payer_totals[p_key][1] += 1

    paid_by_claim_rows = db.execute(
        select(Payment.claim_id, func.coalesce(func.sum(Payment.amount_cents), 0))
        .where(Payment.is_unmatched.is_(False), Payment.claim_id.is_not(None))
        .group_by(Payment.claim_id)
    ).all()
    paid_by_claim = {int(cid): int(val) for cid, val in paid_by_claim_rows if cid is not None}

    open_rows = db.execute(
        select(Claim, Account, Payer)
        .join(Account, Claim.account_id == Account.id)
        .outerjoin(Payer, Claim.payer_id == Payer.id)
        .where(Claim.status != "Denied - Final")
    ).all()
    hospital_remaining: dict[tuple[str, str], int] = defaultdict(int)
    payer_remaining: dict[tuple[int | None, str, bool], int] = defaultdict(int)
    open_remaining_owed_cents = 0
    for claim, account, payer in open_rows:
        paid_cents = paid_by_claim.get(claim.id, 0)
        remaining = max(0, claim.expected_amount_cents - paid_cents)
        if claim.status == "Paid" and paid_cents > 0 and remaining == 0:
            continue
        open_remaining_owed_cents += remaining
        hospital_remaining[(account.id, account.hospital_name)] += remaining
        payer_remaining[payer_bucket_key(payer)] += remaining

    unmatched_payments = db.scalars(
        select(Payment)
        .where(Payment.is_unmatched.is_(True), Payment.dismissed_at.is_(None))
        .order_by(Payment.payment_date.desc(), Payment.id.desc())
    ).all()
    # Headline is the gross amount held: a held -$1,250 reversal adds $1,250, it does not
    # cancel a held positive payment. Reversals are also reported on their own.
    unmatched_total = sum(abs(int(p.amount_cents)) for p in unmatched_payments)
    held_reversals = [p for p in unmatched_payments if int(p.amount_cents) < 0]

    return DashboardRecoveryOut(
        month=month or "all",
        total_matched_recovered_cents=total_matched_cents,
        this_month_recovered_cents=this_month_cents,
        total_matched_payment_count=total_count,
        open_remaining_owed_cents=open_remaining_owed_cents,
        recovery_over_time=[
            RecoveryMonthBucket(month=m, amount_cents=vals[0], payment_count=vals[1])
            for m, vals in sorted(month_totals.items())
        ],
        by_hospital=[
            RecoveryHospitalBucket(
                account_id=acc_id,
                hospital_name=h_name,
                amount_cents=hospital_totals.get(key, [0, 0])[0],
                payment_count=hospital_totals.get(key, [0, 0])[1],
                remaining_owed_cents=hospital_remaining.get(key, 0),
            )
            for key in sorted(
                set(hospital_totals) | set(hospital_remaining),
                key=lambda k: (-hospital_totals.get(k, [0, 0])[0], k[0]),
            )
            for acc_id, h_name in [key]
        ],
        by_payer=[
            RecoveryPayerBucket(
                payer_id=pid,
                payer_name=pname,
                is_unknown=is_unk,
                amount_cents=payer_totals.get(key, [0, 0])[0],
                payment_count=payer_totals.get(key, [0, 0])[1],
                remaining_owed_cents=payer_remaining.get(key, 0),
            )
            for key in sorted(
                set(payer_totals) | set(payer_remaining),
                key=lambda k: (-payer_totals.get(k, [0, 0])[0], k[1]),
            )
            for pid, pname, is_unk in [key]
        ],
        unmatched_quarantine=UnmatchedQuarantineSummary(
            count=len(unmatched_payments),
            total_amount_cents=unmatched_total,
            held_reversal_count=len(held_reversals),
            held_reversal_cents=sum(-int(p.amount_cents) for p in held_reversals),
            items=[
                UnmatchedPaymentItem(
                    id=p.id,
                    account_id=p.account_id,
                    raw_claim_number=p.raw_claim_number,
                    normalized_claim_number=p.normalized_claim_number,
                    payment_date=p.payment_date,
                    amount_cents=p.amount_cents,
                    reference_normalized=p.reference_normalized,
                    data_quality_flags=list(p.data_quality_flags or []),
                )
                for p in unmatched_payments
            ],
        ),
    )


def validate_month_param(raw_month: str | None, *, fallback_today: date) -> str | None:
    """Validate YYYY-MM, or None for all months. fallback_today is unused except for type stability."""
    del fallback_today
    if raw_month is None or not raw_month.strip() or raw_month.strip().lower() == "all":
        return None
    cleaned = raw_month.strip()
    if len(cleaned) != 7 or cleaned[4] != "-":
        raise ValueError("month must be formatted as YYYY-MM")
    year_str, mon_str = cleaned.split("-")
    if not (year_str.isdigit() and mon_str.isdigit()):
        raise ValueError("month must be formatted as YYYY-MM")
    mon = int(mon_str)
    if mon < 1 or mon > 12:
        raise ValueError("month must be between 01 and 12")
    return cleaned
