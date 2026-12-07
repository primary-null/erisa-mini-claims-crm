"""Recovery dashboard endpoints."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.clock import get_today
from app.db.session import get_db
from app.models.user import User
from app.schemas.dashboard import DashboardRecoveryOut
from app.services.dashboard import compute_recovery_dashboard, validate_month_param

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("/recovery", response_model=DashboardRecoveryOut)
def get_recovery_dashboard(
    month: str | None = Query(default=None, description="Target month as YYYY-MM"),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    today: date = Depends(get_today),
) -> DashboardRecoveryOut:
    """Return exact-cent recovery metrics from matched payments and unmatched quarantine."""
    try:
        resolved_month = validate_month_param(month, fallback_today=today)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return compute_recovery_dashboard(
        db,
        month=resolved_month,
        calendar_month=today.strftime("%Y-%m"),
    )
