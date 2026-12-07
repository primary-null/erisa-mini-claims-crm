"""Claims work queue, claim detail, and status transition endpoints."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.clock import get_today, utc_now
from app.db.session import get_db
from app.models.claim import Claim
from app.models.history import ClaimStatusHistory
from app.models.payment import Payment
from app.models.pin import ClaimPin
from app.models.user import User
from app.schemas.claim import (
    ClaimDetailOut,
    ClaimListResponse,
    ClaimPinOut,
    ClaimStatusUpdateRequest,
)
from app.services.audit import record_audit_log
from app.services.importer import refresh_claim_cash_flags
from app.services.work_queue import get_claim_detail, query_work_queue

router = APIRouter(prefix="/api/claims", tags=["claims"])

STALE_VERSION_DETAIL = "Claim was updated by someone else. Refresh and retry."
PIN_LIMIT = 50


def _format_cents(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    return f"{sign}${abs(cents) // 100:,}.{abs(cents) % 100:02d}"


@router.get("", response_model=ClaimListResponse)
def list_claims(
    view: Literal["today", "exceptions", "expired", "closed"] = "today",
    account_id: str | None = None,
    payer_id: int | None = None,
    status: str | None = None,
    q: str | None = None,
    has_flags: bool | None = None,
    pinned: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> ClaimListResponse:
    """List claims for the requested work queue view."""
    return query_work_queue(
        db,
        today=today,
        view=view,
        account_id=account_id,
        payer_id=payer_id,
        status_filter=status,
        q=q,
        has_flags=has_flags,
        user_id=current_user.id,
        pinned_only=pinned,
        page=page,
        page_size=page_size,
    )


@router.get("/{claim_id}", response_model=ClaimDetailOut)
def read_claim(
    claim_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> ClaimDetailOut:
    """Retrieve full detail for a single claim."""
    detail = get_claim_detail(db, claim_id, today=today, user_id=current_user.id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    return detail


def _set_claim_pin(db: Session, claim_id: int, user_id: int, *, pinned: bool) -> ClaimPinOut:
    # Serialize SQLite writers before reading the current pins and enforcing the cap.
    db.execute(text("BEGIN IMMEDIATE"))
    if db.get(Claim, claim_id) is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    user_pins = select(ClaimPin).where(ClaimPin.user_id == user_id)
    existing_pin = db.scalar(user_pins.where(ClaimPin.claim_id == claim_id))
    if pinned == (existing_pin is not None):
        db.rollback()
        return ClaimPinOut(pinned=pinned, claim_id=claim_id)

    if pinned:
        pin_count = db.scalar(select(func.count()).select_from(user_pins.subquery()))
        if pin_count >= PIN_LIMIT:
            raise HTTPException(status_code=422, detail=f"Pin limit is {PIN_LIMIT} claims.")
        db.add(ClaimPin(user_id=user_id, claim_id=claim_id))
    else:
        db.delete(existing_pin)

    record_audit_log(
        db,
        user_id=user_id,
        action="claim.pin" if pinned else "claim.unpin",
        entity_type="claim",
        entity_id=claim_id,
        details={"claim_id": claim_id},
    )
    db.commit()
    return ClaimPinOut(pinned=pinned, claim_id=claim_id)


@router.post("/{claim_id}/pin", response_model=ClaimPinOut)
def pin_claim(
    claim_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimPinOut:
    return _set_claim_pin(db, claim_id, current_user.id, pinned=True)


@router.delete("/{claim_id}/pin", response_model=ClaimPinOut)
def unpin_claim(
    claim_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClaimPinOut:
    return _set_claim_pin(db, claim_id, current_user.id, pinned=False)


@router.post("/{claim_id}/status", response_model=ClaimDetailOut)
def update_claim_status(
    claim_id: int,
    payload: ClaimStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> ClaimDetailOut:
    """Transition a claim's workflow status (reopening Denied - Final requires reason)."""
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    previous_status = claim.status
    new_status = payload.status
    reason = payload.reason.strip() if payload.reason else None

    if previous_status == "Denied - Final" and new_status != "Denied - Final" and not reason:
        raise HTTPException(
            status_code=422,
            detail="A non-empty reason is required to reopen a 'Denied - Final' claim.",
        )

    if new_status == "Paid" and new_status != previous_status:
        paid_cents = int(
            db.scalar(
                select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(
                    Payment.claim_id == claim.id,
                    Payment.is_unmatched.is_(False),
                )
            )
            or 0
        )
        # Net matched cash can be negative once a reversal is attached; that is no more
        # "paid" than $0.00, so both need the explicit acknowledgment.
        if paid_cents <= 0 and not payload.confirm_zero_cash:
            raise HTTPException(
                status_code=422,
                detail=(
                    "Verified matched payments total $0.00 or less "
                    f"({_format_cents(paid_cents)}). A claim is paid when payer money "
                    "arrives. Set confirm_zero_cash=true to record Paid anyway."
                ),
            )

    if payload.expected_version is not None and payload.expected_version != claim.version:
        raise HTTPException(status_code=409, detail=STALE_VERSION_DETAIL)

    if new_status != previous_status:
        # Guarded compare-and-swap so a concurrent writer between our read and this
        # UPDATE cannot be silently overwritten when the caller sent expected_version.
        guard = [Claim.id == claim.id]
        if payload.expected_version is not None:
            guard.append(Claim.version == payload.expected_version)
        result = db.execute(
            update(Claim)
            .where(*guard)
            .values(status=new_status, version=Claim.version + 1)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail=STALE_VERSION_DETAIL)
        db.refresh(claim)
        db.add(
            ClaimStatusHistory(
                claim_id=claim.id,
                changed_by_user_id=current_user.id,
                previous_status=previous_status,
                new_status=new_status,
                reason=reason,
                source="manual",
                changed_at=utc_now(),
            )
        )
        refresh_claim_cash_flags(db, claim)
        record_audit_log(
            db,
            user_id=current_user.id,
            action="claim.status_change",
            entity_type="claim",
            entity_id=claim.id,
            details={
                "account_id": claim.account_id,
                "normalized_claim_number": claim.normalized_claim_number,
                "previous_status": previous_status,
                "new_status": new_status,
            },
        )
        db.commit()

    detail = get_claim_detail(db, claim.id, today=today, user_id=current_user.id)
    assert detail is not None
    return detail
