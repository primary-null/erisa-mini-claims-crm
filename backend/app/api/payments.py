"""Payment endpoints (manual resolution of unmatched remittances)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db.session import get_db
from app.models.user import User
from app.schemas.claim import PaymentOut
from app.schemas.payment import PaymentAttachRequest, PaymentDismissRequest
from app.services.payment_attach import (
    ALREADY_MATCHED_DETAIL,
    PAYMENT_CHANGED_DETAIL,
    ClaimNotFound,
    HeldPaymentRejected,
    PaymentAlreadyMatched,
    PaymentConcurrentlyChanged,
    PaymentNotFound,
    attach_unmatched_payment,
    dismiss_payment_as_duplicate,
)

router = APIRouter(prefix="/api/payments", tags=["payments"])


@router.post("/{payment_id}/attach", response_model=PaymentOut)
def attach_payment(
    payment_id: int,
    payload: PaymentAttachRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentOut:
    """Match a quarantined payment to a claim, even across account/claim-number keys."""
    try:
        payment = attach_unmatched_payment(
            db,
            payment_id=payment_id,
            claim_id=payload.claim_id,
            reason=payload.reason,
            user_id=current_user.id,
            confirm_held=payload.confirm_held,
            payment_date=payload.payment_date,
        )
    except PaymentNotFound:
        raise HTTPException(status_code=404, detail="Payment not found") from None
    except ClaimNotFound:
        raise HTTPException(status_code=404, detail="Claim not found") from None
    except PaymentAlreadyMatched:
        raise HTTPException(status_code=422, detail=ALREADY_MATCHED_DETAIL) from None
    except HeldPaymentRejected as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    except PaymentConcurrentlyChanged:
        raise HTTPException(status_code=409, detail=PAYMENT_CHANGED_DETAIL) from None
    return PaymentOut.model_validate(payment)


@router.post("/{payment_id}/dismiss", response_model=PaymentOut)
def dismiss_payment(
    payment_id: int,
    payload: PaymentDismissRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentOut:
    """Dismiss a quarantined payment as a confirmed duplicate (excluded from all cash)."""
    try:
        payment = dismiss_payment_as_duplicate(
            db,
            payment_id=payment_id,
            reason=payload.reason,
            user_id=current_user.id,
            duplicate_of_payment_id=payload.duplicate_of_payment_id,
        )
    except PaymentNotFound:
        raise HTTPException(status_code=404, detail="Payment not found") from None
    except PaymentAlreadyMatched:
        raise HTTPException(status_code=422, detail=ALREADY_MATCHED_DETAIL) from None
    except HeldPaymentRejected as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
    except PaymentConcurrentlyChanged:
        raise HTTPException(status_code=409, detail=PAYMENT_CHANGED_DETAIL) from None
    return PaymentOut.model_validate(payment)
