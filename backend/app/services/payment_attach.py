"""Manual resolution of quarantined (unmatched) payments."""

from datetime import date

from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.models.claim import Claim
from app.models.payment import Payment
from app.services.audit import record_audit_log
from app.services.importer import refresh_claim_cash_flags

ALREADY_MATCHED_DETAIL = "Payment is already matched."

# Hold flags an analyst may attach past after confirming the row is real cash activity.
CONFIRMABLE_HOLD_FLAGS = ("NEGATIVE_PAYMENT", "ZERO_PAYMENT", "MISSING_PAYMENT_REFERENCE")
# The imported date was a placeholder; the analyst must supply the real one.
DATE_HOLD_FLAG = "INVALID_PAYMENT_DATE"
# Never attachable: the reference already exists with different details.
CONFLICT_HOLD_FLAG = "PAYMENT_REFERENCE_CONFLICT"

_CONFIRM_REASONS = {
    "NEGATIVE_PAYMENT": "it is a negative amount (reversal or recoupment)",
    "ZERO_PAYMENT": "it is a $0.00 payment",
    "MISSING_PAYMENT_REFERENCE": "it has no payment reference",
}

CONFLICT_DETAIL = (
    "This payment cannot be attached: its reference was already imported with different "
    "details (account, claim, amount, or date). Resolve the conflict first, for example by "
    "correcting the payment file and re-importing it."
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
