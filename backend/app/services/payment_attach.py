"""Manual resolution of quarantined (unmatched) payments."""

from sqlalchemy.orm import Session

from app.models.claim import Claim
from app.models.payment import Payment
from app.services.audit import record_audit_log
from app.services.importer import refresh_claim_cash_flags

ALREADY_MATCHED_DETAIL = "Payment is already matched."


class PaymentNotFound(Exception):
    """Payment id does not exist."""


class ClaimNotFound(Exception):
    """Target claim id does not exist."""


class PaymentAlreadyMatched(Exception):
    """Payment is not in the unmatched quarantine."""


def attach_unmatched_payment(
    db: Session,
    *,
    payment_id: int,
    claim_id: int,
    reason: str,
    user_id: int | None,
) -> Payment:
    """Attach a quarantined payment to a claim chosen by an analyst.

    The (account_id, claim number) of the remittance may differ from the
    target claim; that is the purpose of manual resolution. Remittance fields
    are kept exactly as imported. Only this payment is changed.
    """
    payment = db.get(Payment, payment_id)
    if payment is None:
        raise PaymentNotFound
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise ClaimNotFound
    if not payment.is_unmatched or payment.claim_id is not None:
        raise PaymentAlreadyMatched

    payment.claim_id = claim.id
    payment.is_unmatched = False
    db.flush()
    refresh_claim_cash_flags(db, claim)

    record_audit_log(
        db,
        user_id=user_id,
        action="payment.manual_attach",
        entity_type="payment",
        entity_id=payment.id,
        details={
            "payment_id": payment.id,
            "claim_id": claim.id,
            "account_id": payment.account_id,
            "normalized_claim_number": payment.normalized_claim_number,
            "reference_normalized": payment.reference_normalized,
            "target_account_id": claim.account_id,
            "target_normalized_claim_number": claim.normalized_claim_number,
        },
    )
    db.commit()
    db.refresh(payment)
    return payment
