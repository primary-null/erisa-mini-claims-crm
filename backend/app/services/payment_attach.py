"""Manual resolution of quarantined (unmatched) payments."""

from datetime import date

from sqlalchemy import update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.clock import utc_now
from app.models.claim import Claim
from app.models.payment import Payment
from app.services.audit import record_audit_log
from app.services.importer import refresh_claim_cash_flags

ALREADY_MATCHED_DETAIL = "Payment is already matched."
ALREADY_DISMISSED_DETAIL = "Payment was dismissed as a duplicate."
PAYMENT_CHANGED_DETAIL = "Payment was changed by someone else. Refresh and retry."

# Hold flags an analyst may attach past after confirming the row is real cash activity.
CONFIRMABLE_HOLD_FLAGS = (
    "NEGATIVE_PAYMENT",
    "ZERO_PAYMENT",
    "MISSING_PAYMENT_REFERENCE",
    "AMBIGUOUS_PAYMENT_CORRECTION",
)
# The imported date was a placeholder; the analyst must supply the real one.
DATE_HOLD_FLAG = "INVALID_PAYMENT_DATE"
# Never attachable: the reference already exists with different details.
CONFLICT_HOLD_FLAG = "PAYMENT_REFERENCE_CONFLICT"

_CONFIRM_REASONS = {
    "NEGATIVE_PAYMENT": "it is a negative amount (reversal or recoupment)",
    "ZERO_PAYMENT": "it is a $0.00 payment",
    "MISSING_PAYMENT_REFERENCE": "it has no payment reference",
    "AMBIGUOUS_PAYMENT_CORRECTION": (
        "it may be a corrected re-send of more than one earlier payment"
    ),
}

CONFLICT_DETAIL = (
    "This payment cannot be attached: its reference was already imported with different "
    "details (account, claim, amount, or date). If it repeats the first payment, dismiss it "
    "as a confirmed duplicate. If it is a separate payment, dismiss this row and have the "
    "payer re-send it under its own reference. Re-sending the same reference does not "
    "clear this hold."
)
DATE_REQUIRED_DETAIL = (
    "This payment was held because its payment date could not be read; the stored date is "
    "only an import-day placeholder. Enter the real payment_date to attach it."
)
DATE_NOT_ALLOWED_DETAIL = (
    "payment_date can only be supplied for a payment held for an invalid payment date."
)


class PaymentNotFound(Exception):
    """Payment id does not exist."""


class ClaimNotFound(Exception):
    """Target claim id does not exist."""


class PaymentAlreadyMatched(Exception):
    """Payment is not in the unmatched quarantine."""


class PaymentConcurrentlyChanged(Exception):
    """Another request matched or dismissed the payment first."""


class HeldPaymentRejected(Exception):
    """A held payment cannot be attached as requested; ``detail`` says why."""

    def __init__(self, detail: str, *, status_code: int = 422) -> None:
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def confirmation_required_detail(flags: list[str]) -> str:
    reasons = "; ".join(_CONFIRM_REASONS[f] for f in flags)
    return (
        f"This payment is held because {reasons}. Attaching it counts it as verified cash. "
        "Set confirm_held to true to confirm it should be attached."
    )


def attach_unmatched_payment(
    db: Session,
    *,
    payment_id: int,
    claim_id: int,
    reason: str,
    user_id: int | None,
    confirm_held: bool = False,
    payment_date: date | None = None,
) -> Payment:
    """Attach a quarantined payment to a claim chosen by an analyst.

    The (account_id, claim number) of the remittance may differ from the
    target claim; that is the purpose of manual resolution. Remittance fields
    are kept exactly as imported, except a placeholder payment date, which the
    analyst must replace. Only this payment is changed.

    Held rows (see ``PAYMENT_HOLD_FLAGS``):

    - ``PAYMENT_REFERENCE_CONFLICT``: refused (409).
    - ``INVALID_PAYMENT_DATE``: ``payment_date`` is required; it replaces the placeholder
      and the flag is cleared, because the date problem is resolved.
    - ``NEGATIVE_PAYMENT``, ``ZERO_PAYMENT``, ``MISSING_PAYMENT_REFERENCE``: ``confirm_held``
      is required. These flags stay on the row: they still describe the remittance, and
      they keep it out of automatic re-linking if it is ever detached again.

    The audit entry records the reason, the flags acknowledged, and any flag cleared.
    """
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise PaymentNotFound
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise ClaimNotFound
    if payment.dismissed_at is not None:
        raise HeldPaymentRejected(ALREADY_DISMISSED_DETAIL)
    if not payment.is_unmatched or payment.claim_id is not None:
        raise PaymentAlreadyMatched

    flags = list(payment.data_quality_flags or [])
    if CONFLICT_HOLD_FLAG in flags:
        raise HeldPaymentRejected(CONFLICT_DETAIL, status_code=409)
    if DATE_HOLD_FLAG in flags and payment_date is None:
        raise HeldPaymentRejected(DATE_REQUIRED_DETAIL)
    if DATE_HOLD_FLAG not in flags and payment_date is not None:
        raise HeldPaymentRejected(DATE_NOT_ALLOWED_DETAIL)
    needs_confirm = [f for f in CONFIRMABLE_HOLD_FLAGS if f in flags]
    if needs_confirm and not confirm_held:
        raise HeldPaymentRejected(confirmation_required_detail(needs_confirm))

    # Compare-and-swap so a concurrent attach or dismissal cannot both win.
    claimed = db.execute(
        update(Payment)
        .where(
            Payment.id == payment.id,
            Payment.is_unmatched.is_(True),
            Payment.claim_id.is_(None),
            Payment.dismissed_at.is_(None),
        )
        .values(claim_id=claim.id, is_unmatched=False)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        db.rollback()
        raise PaymentConcurrentlyChanged

    cleared_flags: list[str] = []
    placeholder_date = None
    if DATE_HOLD_FLAG in flags and payment_date is not None:
        placeholder_date = payment.payment_date
        payment.payment_date = payment_date
        payment.data_quality_flags = [f for f in flags if f != DATE_HOLD_FLAG]
        flag_modified(payment, "data_quality_flags")
        cleared_flags.append(DATE_HOLD_FLAG)

    payment.claim_id = claim.id
    payment.is_unmatched = False
    db.flush()
    refresh_claim_cash_flags(db, claim)

    details: dict = {
        "payment_id": payment.id,
        "claim_id": claim.id,
        "account_id": payment.account_id,
        "normalized_claim_number": payment.normalized_claim_number,
        "reference_normalized": payment.reference_normalized,
        "target_account_id": claim.account_id,
        "target_normalized_claim_number": claim.normalized_claim_number,
        "reason": reason,
        "hold_flags": flags,
        "acknowledged_flags": needs_confirm,
        "cleared_flags": cleared_flags,
    }
    if placeholder_date is not None:
        details["placeholder_payment_date"] = placeholder_date.isoformat()
        details["payment_date"] = payment.payment_date.isoformat()
    record_audit_log(
        db,
        user_id=user_id,
        action="payment.manual_attach",
        entity_type="payment",
        entity_id=payment.id,
        details=details,
    )
    db.commit()
    db.refresh(payment)
    return payment


def dismiss_payment_as_duplicate(
    db: Session,
    *,
    payment_id: int,
    reason: str,
    user_id: int | None,
    duplicate_of_payment_id: int | None = None,
) -> Payment:
    """Dismiss a quarantined payment as a confirmed duplicate of another remittance.

    The row is kept (its import identity still skips identical re-sends), but it leaves
    the quarantine list and totals and never counts as cash. It is never auto-linked,
    attached, or corrected by a later import. ``duplicate_of_payment_id`` optionally
    names the payment it repeats. The audit entry records the reason and the row.
    """
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise PaymentNotFound
    if payment.dismissed_at is not None:
        raise HeldPaymentRejected(ALREADY_DISMISSED_DETAIL)
    if not payment.is_unmatched or payment.claim_id is not None:
        raise PaymentAlreadyMatched
    if duplicate_of_payment_id is not None:
        if duplicate_of_payment_id == payment.id:
            raise HeldPaymentRejected("A payment cannot be a duplicate of itself.")
        original = db.get(Payment, duplicate_of_payment_id)
        if original is None:
            raise HeldPaymentRejected("duplicate_of_payment_id does not match a payment.")
        if original.dismissed_at is not None:
            raise HeldPaymentRejected(
                "duplicate_of_payment_id names a payment that was itself dismissed."
            )

    dismissed = db.execute(
        update(Payment)
        .where(
            Payment.id == payment.id,
            Payment.is_unmatched.is_(True),
            Payment.claim_id.is_(None),
            Payment.dismissed_at.is_(None),
        )
        .values(
            dismissed_at=utc_now(),
            dismissed_by_user_id=user_id,
            dismissal_reason=reason,
            duplicate_of_payment_id=duplicate_of_payment_id,
        )
        .execution_options(synchronize_session=False)
    )
    if dismissed.rowcount != 1:
        db.rollback()
        raise PaymentConcurrentlyChanged

    record_audit_log(
        db,
        user_id=user_id,
        action="payment.dismiss_duplicate",
        entity_type="payment",
        entity_id=payment.id,
        details={
            "payment_id": payment.id,
            "account_id": payment.account_id,
            "normalized_claim_number": payment.normalized_claim_number,
            "reference_normalized": payment.reference_normalized,
            "amount_cents": payment.amount_cents,
            "payment_date": payment.payment_date.isoformat(),
            "hold_flags": list(payment.data_quality_flags or []),
            "duplicate_of_payment_id": duplicate_of_payment_id,
            "reason": reason,
        },
    )
    db.commit()
    db.refresh(payment)
    return payment
