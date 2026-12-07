"""Per-user LLM horsepower grants (``llm_user_alloc``).

The desk default stays ``llm_desk_choice`` for everyone. Extra horsepower is a
per-user grant an admin chooses; role/rank is only a hint. Horsepower decides
which catalog models a user's slots may use:

- ``desk``: inherit the desk choice. A primary override is rejected unless it
  *is* the desk choice (then it is stored as "inherit"); secondary is rejected.
- ``work``: local catalog models of tier compact or work.
- ``bulk``: local compact, work, or bulk.
- ``zdr``: any local tier (compact/work/bulk) plus the ZDR model when ZDR is
  configured. Secondary ZDR with a local primary is the intended dual-agent
  path: real concurrency, because ZDR is HTTPS and does not touch the GPU.

Two *local* slots never run as concurrent GPU loads on the 8 GB card: both go
through ``run_with_local_warmup``, which serializes model loads on the existing
warmup single-flight lock.

Validation uses the persisted catalog only (no network in an admin PATCH); the
admin UI refreshes it via ``GET /api/local/models``.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.config import Settings
from app.models.llm import (
    HORSEPOWER_BULK,
    HORSEPOWER_DESK,
    HORSEPOWER_WORK,
    HORSEPOWER_ZDR,
    PROVIDER_LOCAL,
    PROVIDER_ZDR,
    TIER_BULK,
    TIER_COMPACT,
    TIER_WORK,
    LlmModelCatalog,
    LlmUserAlloc,
)
from app.schemas.llm_alloc import LlmAllocIn, LlmAllocOut, LlmSelfAllocIn, LlmSlotIn, LlmSlotOut
from app.services.llm_target import get_user_alloc, resolve_desk_target
from app.services.local_runtime import canonical_model_name, classify_model

HORSEPOWER_LOCAL_TIERS: dict[str, frozenset[str]] = {
    HORSEPOWER_DESK: frozenset(),
    HORSEPOWER_WORK: frozenset({TIER_COMPACT, TIER_WORK}),
    HORSEPOWER_BULK: frozenset({TIER_COMPACT, TIER_WORK, TIER_BULK}),
    HORSEPOWER_ZDR: frozenset({TIER_COMPACT, TIER_WORK, TIER_BULK}),
}


class LlmAllocError(Exception):
    """Rejected grant. ``status_code`` is 422 (invalid) or 403 (not yours to change)."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message

    def to_detail(self) -> dict[str, str]:
        return {"error": self.message, "code": self.code}


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------


def _slot_out(provider: str | None, model: str | None) -> LlmSlotOut | None:
    if not provider or not model:
        return None
    return LlmSlotOut(provider=provider, model=model)


def alloc_out(row: LlmUserAlloc | None) -> LlmAllocOut | None:
    """Public view of a grant; None means desk default."""
    if row is None:
        return None
    primary = _slot_out(row.primary_provider, row.primary_model)
    secondary = _slot_out(row.secondary_provider, row.secondary_model)
    if row.horsepower == HORSEPOWER_DESK and primary is None and secondary is None:
        return None
    return LlmAllocOut(horsepower=row.horsepower, primary=primary, secondary=secondary)


def alloc_out_for_user(db: Session, user_id: int) -> LlmAllocOut | None:
    return alloc_out(get_user_alloc(db, user_id))


def alloc_outs_by_user(db: Session) -> dict[int, LlmAllocOut]:
    """All grants keyed by user id; empty when the table is not migrated yet."""
    try:
        rows = db.scalars(select(LlmUserAlloc)).all()
    except SQLAlchemyError:
        db.rollback()
        return {}
    out: dict[int, LlmAllocOut] = {}
    for row in rows:
        view = alloc_out(row)
        if view is not None:
            out[row.user_id] = view
    return out


def horsepower_of(db: Session, user_id: int) -> str:
    row = get_user_alloc(db, user_id)
    return row.horsepower if row is not None else HORSEPOWER_DESK


def audit_details(user_id: int, view: LlmAllocOut | None) -> dict:
    """``llm.alloc`` audit payload: names only, no keys, no PHI."""
    if view is None:
        return {"user_id": user_id, "horsepower": HORSEPOWER_DESK, "primary": None, "secondary": None}
    return {
        "user_id": user_id,
        "horsepower": view.horsepower,
        "primary": view.primary.model_dump() if view.primary else None,
        "secondary": view.secondary.model_dump() if view.secondary else None,
    }


# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------


def _not_allowed(which: str, horsepower: str, what: str) -> LlmAllocError:
    return LlmAllocError(
        422,
        "not_allowed_by_horsepower",
        f"{which.capitalize()} model {what} is not allowed by {horsepower} horsepower.",
    )


def validate_slot(
    db: Session,
    settings: Settings,
    *,
    horsepower: str,
    slot: LlmSlotIn,
    which: str,
) -> tuple[str, str]:
    """Return the stored (provider, model) for a slot, or raise LlmAllocError (422)."""
    requested = slot.model.strip()
    if slot.provider == PROVIDER_ZDR:
        if horsepower != HORSEPOWER_ZDR:
            raise _not_allowed(which, horsepower, "on ZDR")
        if not settings.zdr_configured:
            raise LlmAllocError(
                422,
                "zdr_unconfigured",
                "ZDR provider is not configured (set LLM_ZDR_BASE_URL as https, "
                "LLM_ZDR_API_KEY, and LLM_ZDR_MODEL).",
            )
        zdr_model = settings.llm_zdr_model.strip()
        chosen = requested or zdr_model
        if chosen != zdr_model:
            raise LlmAllocError(
                422, "model_not_in_catalog", "Model is not the configured ZDR model."
            )
        return PROVIDER_ZDR, chosen

    if not settings.llm_base_url.strip():
        raise LlmAllocError(
            422, "local_unconfigured", "Local LLM is not configured (set LLM_BASE_URL)."
        )
    if not requested:
        raise LlmAllocError(422, "model_required", "Model is required.")
    rows = list(
        db.scalars(select(LlmModelCatalog).where(LlmModelCatalog.source == PROVIDER_LOCAL))
    )
    wanted = canonical_model_name(requested)
    match = next((r for r in rows if canonical_model_name(r.name) == wanted), None)
    env_model = settings.llm_model.strip()
    if match is not None:
        name, tier = match.name, match.tier
    elif not rows and env_model and canonical_model_name(env_model) == wanted:
        name, tier = env_model, classify_model(env_model)[0]
    else:
        raise LlmAllocError(
            422, "model_not_in_catalog", "Model is not installed in the local Ollama catalog."
        )
    if tier not in HORSEPOWER_LOCAL_TIERS.get(horsepower, frozenset()):
        raise _not_allowed(which, horsepower, f"tier {tier}")
    return PROVIDER_LOCAL, name


def _is_desk_choice(db: Session, settings: Settings, slot: LlmSlotIn) -> bool:
    desk = resolve_desk_target(db, settings)
    if slot.provider != desk.provider:
        return False
    requested = slot.model.strip()
    if slot.provider == PROVIDER_ZDR:
        return (requested or settings.llm_zdr_model.strip()) == desk.model
    return bool(requested) and canonical_model_name(requested) == canonical_model_name(desk.model)


# ---------------------------------------------------------------------------
# Write (caller audits and commits)
# ---------------------------------------------------------------------------


def _delete_alloc(db: Session, user_id: int) -> None:
    row = db.get(LlmUserAlloc, user_id)
    if row is not None:
        db.delete(row)
        db.flush()


def set_user_alloc(
    db: Session,
    settings: Settings,
    *,
    user_id: int,
    payload: LlmAllocIn | None,
) -> LlmAllocOut | None:
    """Admin grant: replace ``user_id``'s allocation. None/desk-inherit removes the row."""
    if payload is None:
        _delete_alloc(db, user_id)
        return None

    horsepower = payload.horsepower
    if horsepower == HORSEPOWER_DESK:
        if payload.secondary is not None:
            raise LlmAllocError(
                422,
                "secondary_not_allowed",
                "Desk horsepower cannot have a second agent; grant work, bulk, or zdr first.",
            )
        if payload.primary is not None and not _is_desk_choice(db, settings, payload.primary):
            raise LlmAllocError(
                422,
                "not_allowed_by_horsepower",
                "Desk horsepower inherits the desk model; grant more horsepower to override it.",
            )
        _delete_alloc(db, user_id)
        return None

    primary = (
        validate_slot(db, settings, horsepower=horsepower, slot=payload.primary, which="primary")
        if payload.primary is not None
        else None
    )
    secondary = (
        validate_slot(
            db, settings, horsepower=horsepower, slot=payload.secondary, which="secondary"
        )
        if payload.secondary is not None
        else None
    )

    row = db.get(LlmUserAlloc, user_id)
    if row is None:
        row = LlmUserAlloc(user_id=user_id)
        db.add(row)
    row.horsepower = horsepower
    row.primary_provider, row.primary_model = primary or (None, None)
    row.secondary_provider, row.secondary_model = secondary or (None, None)
    row.updated_at = utc_now()
    db.flush()
    return alloc_out(row)


def set_self_primary(
    db: Session,
    settings: Settings,
    *,
    user_id: int,
    payload: LlmSelfAllocIn,
) -> LlmAllocOut | None:
    """Signed-in user picks their own primary within the grant they already have.

    Raising (or otherwise changing) horsepower is admin-only: 403.
    """
    row = get_user_alloc(db, user_id)
    current = row.horsepower if row is not None else HORSEPOWER_DESK
    if payload.horsepower is not None and payload.horsepower != current:
        raise LlmAllocError(
            403, "horsepower_admin_only", "Only an admin can change LLM horsepower."
        )

    if current == HORSEPOWER_DESK or row is None:
        if payload.primary is not None and not _is_desk_choice(db, settings, payload.primary):
            raise LlmAllocError(
                422,
                "not_allowed_by_horsepower",
                "Desk horsepower inherits the desk model; ask an admin for more horsepower.",
            )
        return alloc_out(row)

    primary = (
        validate_slot(db, settings, horsepower=current, slot=payload.primary, which="primary")
        if payload.primary is not None
        else None
    )
    row.primary_provider, row.primary_model = primary or (None, None)
    row.updated_at = utc_now()
    db.flush()
    return alloc_out(row)
