"""Read-only AI summary and narrative API endpoints."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.clock import get_today
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.schemas.ai import (
    ClaimAiSummaryOut,
    DashboardAiNarrativeOut,
    DashboardNarrativeRequest,
)
from app.services.ai_service import (
    LlmBadGatewayError,
    LlmUnavailableError,
    LocalLlmUnavailableError,
    RemoteLlmUnavailableError,
    generate_claim_ai_summary,
    generate_dashboard_ai_narrative,
    run_with_local_warmup,
)
from app.services.audit import record_audit_log
from app.services.dashboard import compute_recovery_dashboard, validate_month_param
from app.services.llm_target import SLOT_PRIMARY, SLOT_SECONDARY, resolve_llm_target
from app.services.work_queue import get_claim_detail

router = APIRouter(tags=["ai"])

LOCAL_WARMUP_HEADER = "X-Local-LLM-Warmup"


def _local_unavailable_http(exc: LocalLlmUnavailableError) -> HTTPException:
    """503 with a structured detail; `detail.error` is the line the desk renders."""
    detail = exc.to_detail()
    return HTTPException(
        status_code=503,
        detail=detail,
        headers={
            "Retry-After": str(detail["retry_after_seconds"]),
            LOCAL_WARMUP_HEADER: exc.outcome.status,
        },
    )


def _remote_unavailable_http(exc: RemoteLlmUnavailableError) -> HTTPException:
    """ZDR 503: structured detail with a stable `code`; never echoes upstream bodies."""
    return HTTPException(status_code=503, detail=exc.to_detail())


@router.post("/api/claims/{claim_id}/ai-summary", response_model=ClaimAiSummaryOut)
def claim_ai_summary(
    claim_id: int,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    today: date = Depends(get_today),
) -> ClaimAiSummaryOut:
    """Generate a read-only, PHI-scrubbed AI summary for a single claim."""
    detail = get_claim_detail(db, claim_id, today=today)
    if detail is None:
        raise HTTPException(status_code=404, detail="Claim not found")

    target = resolve_llm_target(db, settings, user=current_user, slot=SLOT_PRIMARY)
    try:
        result, warmup = run_with_local_warmup(
            lambda: generate_claim_ai_summary(detail, settings=settings, target=target),
            settings=settings,
            target=target,
        )
    except LocalLlmUnavailableError as exc:
        raise _local_unavailable_http(exc) from exc
    except RemoteLlmUnavailableError as exc:
        raise _remote_unavailable_http(exc) from exc
    except LlmUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LlmBadGatewayError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    record_audit_log(
        db,
        user_id=current_user.id,
        action="ai.claim_summary",
        entity_type="claim",
        entity_id=claim_id,
        details={
            "model": target.model,
            "provider": target.provider,
            "phi_redacted": True,
            "local_warmup": warmup.status,
        },
    )
    db.commit()
    response.headers[LOCAL_WARMUP_HEADER] = warmup.status
    return result


@router.post("/api/dashboard/ai-narrative", response_model=DashboardAiNarrativeOut)
def dashboard_ai_narrative(
    response: Response,
    payload: DashboardNarrativeRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    today: date = Depends(get_today),
) -> DashboardAiNarrativeOut:
    """Generate a read-only AI narrative for the recovery dashboard."""
    try:
        resolved_month = validate_month_param(
            payload.month if payload else None, fallback_today=today
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    dashboard = compute_recovery_dashboard(
        db,
        month=resolved_month,
        calendar_month=today.strftime("%Y-%m"),
    )
    # Second agent when this user has one (e.g. ZDR beside a local primary), else primary.
    target = resolve_llm_target(db, settings, user=current_user, slot=SLOT_SECONDARY)
    try:
        result, warmup = run_with_local_warmup(
            lambda: generate_dashboard_ai_narrative(dashboard, settings=settings, target=target),
            settings=settings,
            target=target,
        )
    except LocalLlmUnavailableError as exc:
        raise _local_unavailable_http(exc) from exc
    except RemoteLlmUnavailableError as exc:
        raise _remote_unavailable_http(exc) from exc
    except LlmUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except LlmBadGatewayError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    record_audit_log(
        db,
        user_id=current_user.id,
        action="ai.dashboard_narrative",
        entity_type="dashboard",
        entity_id=resolved_month,
        details={
            "model": target.model,
            "provider": target.provider,
            "phi_redacted": True,
            "local_warmup": warmup.status,
        },
    )
    db.commit()
    response.headers[LOCAL_WARMUP_HEADER] = warmup.status
    return result
