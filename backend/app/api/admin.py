"""Admin back-office API. Analysts receive 403."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.admin import AdminOverviewOut, AdminUserOut, AdminUserUpdate
from app.schemas.auth import DeskPlanOut
from app.services.audit import record_audit_log
from app.services.desk_policy import get_plan_payload, upgrade_to_recovery
from app.services.llm_alloc import (
    LlmAllocError,
    alloc_out_for_user,
    alloc_outs_by_user,
    audit_details,
    set_user_alloc,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])

ALLOWED_ROLES = frozenset({"analyst", "lead", "admin"})


def _plan_out(db: Session) -> DeskPlanOut:
    return DeskPlanOut.model_validate(get_plan_payload(db))


def _overview(db: Session) -> AdminOverviewOut:
    users = db.scalars(select(User).order_by(User.role, User.email)).all()
    allocs = alloc_outs_by_user(db)
    items = []
    for row in users:
        item = AdminUserOut.model_validate(row)
        item.llm_alloc = allocs.get(row.id)
        items.append(item)
    return AdminOverviewOut(
        users=items,
        analyst_count=sum(1 for item in items if item.role == "analyst"),
        lead_count=sum(1 for item in items if item.role == "lead"),
        admin_count=sum(1 for item in items if item.role == "admin"),
        plan=_plan_out(db),
    )


@router.get("/overview", response_model=AdminOverviewOut)
def get_admin_overview(
    _admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> AdminOverviewOut:
    """List desk users, ranks, and software plan. No password hashes."""
    return _overview(db)


@router.patch("/users/{user_id}", response_model=AdminUserOut)
def patch_admin_user(
    user_id: int,
    payload: AdminUserUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AdminUserOut:
    """Promote, deactivate, set a desk pairing, or grant LLM horsepower. Last admin stays."""
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")

    next_role = target.role
    if payload.role is not None:
        role = payload.role.strip().lower()
        if role not in ALLOWED_ROLES:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Role must be analyst, lead, or admin.",
            )
        next_role = role

    next_active = target.is_active if payload.is_active is None else payload.is_active

    admin_count = db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))) or 0
    losing_admin = target.role == "admin" and target.is_active and (
        next_role != "admin" or next_active is False
    )
    if losing_admin and admin_count <= 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The last admin cannot be demoted or deactivated.",
        )

    target.role = next_role
    target.is_active = next_active
    details: dict = {"role": target.role, "is_active": target.is_active}
    if "desk_layout" in payload.model_fields_set:
        layout = payload.desk_layout.model_dump() if payload.desk_layout is not None else None
        target.desk_layout = layout
        details["desk_layout"] = layout
    record_audit_log(
        db,
        user_id=admin.id,
        action="admin.user.update",
        entity_type="user",
        entity_id=target.id,
        details=details,
    )
    if "llm_alloc" in payload.model_fields_set:
        try:
            view = set_user_alloc(db, settings, user_id=target.id, payload=payload.llm_alloc)
        except LlmAllocError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail=exc.to_detail()) from exc
        except OperationalError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error": "LLM allocation is not migrated; run `alembic upgrade head` in backend/.",
                    "code": "alloc_unmigrated",
                },
            ) from exc
        record_audit_log(
            db,
            user_id=admin.id,
            action="llm.alloc",
            entity_type="user",
            entity_id=target.id,
            details=audit_details(target.id, view),
        )
    db.commit()
    db.refresh(target)
    out = AdminUserOut.model_validate(target)
    out.llm_alloc = alloc_out_for_user(db, target.id)
    return out


@router.post("/plan/upgrade", response_model=DeskPlanOut)
def post_plan_upgrade(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
) -> DeskPlanOut:
    """Move this local CRM from Desk to Recovery. Demo has no billing."""
    before = get_plan_payload(db)
    upgrade_to_recovery(db)
    record_audit_log(
        db,
        user_id=admin.id,
        action="admin.plan.upgrade",
        entity_type="desk_policy",
        entity_id=1,
        details={"from": before["key"], "to": "recovery"},
    )
    db.commit()
    return _plan_out(db)
