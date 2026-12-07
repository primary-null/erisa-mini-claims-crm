"""Authenticated local runtime, model catalog/selection, and warmup endpoints."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_current_admin, get_current_user
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.models.user import User
from app.services.audit import record_audit_log
from app.services.llm_alloc import horsepower_of
from app.services.llm_target import (
    SLOT_PRIMARY,
    Slot,
    get_user_alloc,
    resolve_llm_target,
    target_for,
)
from app.services.local_runtime import (
    LocalLlmNotConfiguredError,
    ModelSelectionError,
    get_local_runtime,
    get_models_envelope,
    select_desk_model,
    warmup_local_llm,
)

router = APIRouter(prefix="/api/local", tags=["local"])


def _catalog_unmigrated(db: Session, exc: OperationalError) -> HTTPException:
    db.rollback()
    return HTTPException(
        status_code=503,
        detail={
            "error": "Model catalog is not migrated; run `alembic upgrade head` in backend/.",
            "code": "catalog_unmigrated",
        },
    )


class LocalRuntimeCacheOut(BaseModel):
    ollama_tags_cached: bool
    ttl_seconds: int


class LocalHardwareHintOut(BaseModel):
    profile: str
    ram_gb_hint: int
    gpu_hint: str
    note: str


class LlmSlotRuntimeOut(BaseModel):
    """One agent slot for this user. Names only: no URLs, no keys."""

    provider: Literal["local", "zdr"]
    model: str
    configured: bool


class LlmSlotsOut(BaseModel):
    primary: LlmSlotRuntimeOut
    secondary: LlmSlotRuntimeOut | None = None


class LocalRuntimeOut(BaseModel):
    provider: Literal["local", "zdr"]
    llm_configured: bool
    llm_reachable: bool | None
    llm_model: str
    llm_timeout_seconds: int | float
    warmup_recommended: bool
    ollama_detected: bool
    cache: LocalRuntimeCacheOut
    hardware: LocalHardwareHintOut
    horsepower: Literal["desk", "work", "bulk", "zdr"] = "desk"
    secondary_model: str = ""
    slots: LlmSlotsOut | None = None


class LocalWarmupOut(BaseModel):
    ok: bool
    llm_model: str
    warm: bool
    error: str | None = None
    load_duration_ms: int | None = None
    total_duration_ms: int | None = None
    eval_count: int | None = None


class LlmCatalogItemOut(BaseModel):
    name: str
    source: Literal["local", "zdr"]
    tier: Literal["compact", "work", "bulk"] | None
    parameter_size: str | None
    size_bytes: int | None
    family: str | None
    fits_vram_hint: bool
    icon_hint: Literal["cpu", "gpu", "cloud"]
    last_seen_at: str | None


class LlmCatalogCacheOut(BaseModel):
    persisted: bool
    ollama_tags_cached: bool
    ttl_seconds: int
    catalog_refreshed_at: str | None


class LlmModelsOut(BaseModel):
    provider: Literal["local", "zdr"]
    selected_model: str
    zdr_configured: bool
    llm_reachable: bool | None
    catalog: list[LlmCatalogItemOut]
    cache: LlmCatalogCacheOut


class LlmModelSelectIn(BaseModel):
    provider: Literal["local", "zdr"]
    model: str = Field(default="", max_length=200)


def _slot_runtime(target) -> LlmSlotRuntimeOut:
    return LlmSlotRuntimeOut(
        provider=target.provider,
        model=target.model if target.configured else "",
        configured=target.configured,
    )


@router.get("/runtime", response_model=LocalRuntimeOut)
def read_local_runtime(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LocalRuntimeOut:
    """This user's primary target (grant over desk choice over env), reachability, and hints.

    ``secondary_model`` / ``slots.secondary`` describe the optional second agent.
    """
    primary = resolve_llm_target(db, settings, user=current_user, slot=SLOT_PRIMARY)
    data = get_local_runtime(settings, db=db, target=primary)
    alloc = get_user_alloc(db, current_user.id)
    secondary = None
    if (
        alloc is not None
        and alloc.horsepower != "desk"
        and alloc.secondary_provider
        and alloc.secondary_model
    ):
        secondary = target_for(settings, alloc.secondary_provider, alloc.secondary_model)
    return LocalRuntimeOut(
        **data,
        horsepower=horsepower_of(db, current_user.id),
        secondary_model=(secondary.model if secondary is not None and secondary.configured else ""),
        slots=LlmSlotsOut(
            primary=_slot_runtime(primary),
            secondary=_slot_runtime(secondary) if secondary is not None else None,
        ),
    )


@router.post(
    "/warmup",
    response_model=LocalWarmupOut,
    response_model_exclude_none=True,
)
def trigger_local_warmup(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    slot: Slot = SLOT_PRIMARY,
) -> LocalWarmupOut:
    """Warm this user's slot model (default primary; no claim data). ZDR skips Ollama."""
    target = resolve_llm_target(db, settings, user=current_user, slot=slot)
    try:
        result = warmup_local_llm(settings, db=db, target=target)
    except LocalLlmNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return LocalWarmupOut(**result)


@router.get("/models", response_model=LlmModelsOut)
def read_llm_models(
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LlmModelsOut:
    """Persisted model catalog (last-known local models survive Ollama outages/restarts)."""
    try:
        return LlmModelsOut(**get_models_envelope(db, settings))
    except OperationalError as exc:
        raise _catalog_unmigrated(db, exc) from exc


@router.post("/models/select", response_model=LlmModelsOut)
def select_llm_model(
    payload: LlmModelSelectIn,
    current_user: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LlmModelsOut:
    """Admin only: switch the desk's provider/model without restarting the API."""
    try:
        envelope = select_desk_model(
            db, settings, provider=payload.provider, model=payload.model
        )
    except OperationalError as exc:
        raise _catalog_unmigrated(db, exc) from exc
    except ModelSelectionError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": exc.message, "code": exc.code},
        ) from exc

    record_audit_log(
        db,
        user_id=current_user.id,
        action="llm.select_model",
        entity_type="llm_desk_choice",
        entity_id=1,
        details={"provider": envelope["provider"], "model": envelope["selected_model"]},
    )
    db.commit()
    return LlmModelsOut(**envelope)
