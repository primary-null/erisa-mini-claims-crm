"""Desk software plan for the local demo (desk → recovery)."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.models.desk_policy import (
    PLAN_DESK,
    PLAN_LABELS,
    PLAN_RECOVERY,
    DeskPolicy,
)

POLICY_ROW_ID = 1


def ensure_desk_policy(db: Session) -> DeskPolicy:
    row = db.get(DeskPolicy, POLICY_ROW_ID)
    if row is None:
        row = DeskPolicy(id=POLICY_ROW_ID, plan=PLAN_DESK, upgraded_at=None)
        db.add(row)
        db.flush()
    return row


def get_plan_payload(db: Session) -> dict[str, str | bool]:
    row = ensure_desk_policy(db)
    key = row.plan if row.plan in PLAN_LABELS else PLAN_DESK
    return {
        "key": key,
        "label": PLAN_LABELS[key],
        "can_upgrade": key == PLAN_DESK,
    }


def upgrade_to_recovery(db: Session) -> DeskPolicy:
    row = ensure_desk_policy(db)
    if row.plan == PLAN_RECOVERY:
        return row
    row.plan = PLAN_RECOVERY
    row.upgraded_at = utc_now()
    db.flush()
    return row
