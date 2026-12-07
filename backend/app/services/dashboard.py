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


def compute_recovery_dashboard(db: Session, *, month: str) -> DashboardRecoveryOut:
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

    month_totals: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    hospital_totals: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0])
    payer_totals: dict[tuple[int | None, str, bool], list[int]] = defaultdict(lambda: [0, 0])

    for payment, _claim, account, payer in matched_rows:
        amt = int(payment.amount_cents)
        total_matched_cents += amt
        total_count += 1

        pm_key = payment.payment_date.strftime("%Y-%m")
        month_totals[pm_key][0] += amt
        month_totals[pm_key][1] += 1
        if pm_key == month:
            this_month_cents += amt

        h_key = (account.id, account.hospital_name)
        hospital_totals[h_key][0] += amt
        hospital_totals[h_key][1] += 1

        if payer is None or payer.is_unknown:
            p_key = (payer.id if payer and not payer.is_unknown else None, "Unknown Payer", True)
        else:
            p_key = (payer.id, payer.name, False)
        payer_totals[p_key][0] += amt
        payer_totals[p_key][1] += 1

    # Open remaining owed pipeline (excludes Denied - Final and Paid claims)
    paid_by_claim_rows = db.execute(
        select(Payment.claim_id, func.coalesce(func.sum(Payment.amount_cents), 0))
        .where(Payment.is_unmatched.is_(False), Payment.claim_id.is_not(None))
        .group_by(Payment.claim_id)
    ).all()
    paid_by_claim = {int(cid): int(val) for cid, val in paid_by_claim_rows if cid is not None}

    open_claims = db.scalars(
        select(Claim).where(Claim.status.notin_(("Denied - Final", "Paid")))
    ).all()
    open_remaining_owed_cents = sum(
        max(0, c.expected_amount_cents - paid_by_claim.get(c.id, 0)) for c in open_claims
    )

    unmatched_payments = db.scalars(
        select(Payment)
        .where(Payment.is_unmatched.is_(True))
        .order_by(Payment.payment_date.desc(), Payment.id.desc())
    ).all()
    unmatched_total = sum(int(p.amount_cents) for p in unmatched_payments)

    return DashboardRecoveryOut(
        month=month,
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
                amount_cents=vals[0],
                payment_count=vals[1],
            )
            for (acc_id, h_name), vals in sorted(
                hospital_totals.items(), key=lambda kv: (-kv[1][0], kv[0][0])
            )
        ],
        by_payer=[
            RecoveryPayerBucket(
                payer_id=pid,
                payer_name=pname,
                is_unknown=is_unk,
                amount_cents=vals[0],
                payment_count=vals[1],
            )
            for (pid, pname, is_unk), vals in sorted(
                payer_totals.items(), key=lambda kv: (-kv[1][0], kv[0][1])
            )
        ],
        unmatched_quarantine=UnmatchedQuarantineSummary(
            count=len(unmatched_payments),
            total_amount_cents=unmatched_total,
            items=[
                UnmatchedPaymentItem(
                    id=p.id,
                    account_id=p.account_id,
                    raw_claim_number=p.raw_claim_number,
                    normalized_claim_number=p.normalized_claim_number,
                    payment_date=p.payment_date,
                    amount_cents=p.amount_cents,
                    reference_normalized=p.reference_normalized,
                )
                for p in unmatched_payments
            ],
        ),
    )


def validate_month_param(raw_month: str | None, *, fallback_today: date) -> str:
    """Validate YYYY-MM query parameter or fall back to current month."""
    if raw_month is None or not raw_month.strip():
        return fallback_today.strftime("%Y-%m")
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
