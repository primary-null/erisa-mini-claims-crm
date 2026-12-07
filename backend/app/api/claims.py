"""Claims work queue, claim detail, and status transition endpoints."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.clock import get_today, utc_now
from app.db.session import get_db
from app.models.claim import Claim
from app.models.history import ClaimStatusHistory
from app.models.user import User
from app.schemas.claim import (
    ClaimDetailOut,
    ClaimListResponse,
    ClaimStatusUpdateRequest,
)
from app.services.audit import record_audit_log
from app.services.importer import refresh_claim_cash_flags
from app.services.work_queue import get_claim_detail, query_work_queue

router = APIRouter(prefix="/api/claims", tags=["claims"])


@router.get("", response_model=ClaimListResponse)
def list_claims(
    view: Literal["today", "exceptions", "expired", "closed"] = "today",
    account_id: str | None = None,
    payer_id: int | None = None,
    status: str | None = None,
    q: str | None = None,
    has_flags: bool | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    _current_user: User = Depends(get_current_user),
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
        page=page,
        page_size=page_size,
    )


@router.get("/{claim_id}", response_model=ClaimDetailOut)
def read_claim(
    claim_id: int,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> ClaimDetailOut:
    """Retrieve full detail for a single claim."""
    detail = get_claim_detail(db, claim_id, today=today)
    if detail is None:
        raise HTTPException(status_code=404, detail="Claim not found")
    return detail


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

    if new_status != previous_status:
        claim.status = new_status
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

    detail = get_claim_detail(db, claim.id, today=today)
    assert detail is not None
    return detail
