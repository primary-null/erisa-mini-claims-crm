"""Claim activity creation and revision-tracked editing endpoints."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import get_current_user
from app.core.clock import get_today, utc_now
from app.db.session import get_db
from app.models.activity import Activity, ActivityRevision
from app.models.claim import Claim
from app.models.user import User
from app.schemas.activity import ActivityCreate, ActivityOut, ActivityUpdate
from app.services.audit import record_audit_log

router = APIRouter(tags=["activities"])


@router.post("/api/claims/{claim_id}/activities", response_model=ActivityOut, status_code=201)
def create_claim_activity(
    claim_id: int,
    payload: ActivityCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> ActivityOut:
    """Create a manual activity stamped with the authenticated analyst."""
    claim = db.get(Claim, claim_id)
    if claim is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    activity = Activity(
        claim_id=claim.id,
        user_id=current_user.id,
        author_name=current_user.full_name,
        activity_date=payload.activity_date or today,
        type=payload.type,
        note=payload.note.strip(),
        source="manual",
        source_fingerprint=None,
    )
    db.add(activity)
    db.flush()

    record_audit_log(
        db,
        user_id=current_user.id,
        action="activity.create",
        entity_type="activity",
        entity_id=activity.id,
        details={"claim_id": claim.id, "type": activity.type},
    )
    db.commit()

    loaded = db.scalar(
        select(Activity)
        .options(selectinload(Activity.revisions))
        .where(Activity.id == activity.id)
        .execution_options(populate_existing=True)
    )
    return ActivityOut.model_validate(loaded)


@router.patch("/api/activities/{activity_id}", response_model=ActivityOut)
def update_activity(
    activity_id: int,
    payload: ActivityUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ActivityOut:
    """Edit an activity and append an immutable ActivityRevision entry."""
    activity = db.scalar(
        select(Activity)
        .options(selectinload(Activity.revisions))
        .where(Activity.id == activity_id)
    )
    if activity is None:
        raise HTTPException(status_code=404, detail="Activity not found")

    new_type = payload.type if payload.type is not None else activity.type
    new_note = payload.note.strip() if payload.note is not None else activity.note
    new_date = payload.activity_date if payload.activity_date is not None else activity.activity_date

    if (
        new_type != activity.type
        or new_note != activity.note
        or new_date != activity.activity_date
    ):
        revision = ActivityRevision(
            activity_id=activity.id,
            edited_by_user_id=current_user.id,
            previous_type=activity.type,
            new_type=new_type,
            previous_note=activity.note,
            new_note=new_note,
            previous_activity_date=activity.activity_date,
            new_activity_date=new_date,
            edit_reason=payload.edit_reason.strip() if payload.edit_reason else None,
            edited_at=utc_now(),
        )
        db.add(revision)
        activity.type = new_type
        activity.note = new_note
        activity.activity_date = new_date

        record_audit_log(
            db,
            user_id=current_user.id,
            action="activity.edit",
            entity_type="activity",
            entity_id=activity.id,
            details={"claim_id": activity.claim_id, "type": new_type},
        )
        db.commit()

    loaded = db.scalar(
        select(Activity)
        .options(selectinload(Activity.revisions))
        .where(Activity.id == activity.id)
        .execution_options(populate_existing=True)
    )
    return ActivityOut.model_validate(loaded)
