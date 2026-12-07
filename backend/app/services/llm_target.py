"""Resolve which LLM provider/model the desk's AI routes call right now.

Precedence: an admin-pinned ``llm_desk_choice`` row (``admin_set``) wins over
env. Until someone calls ``POST /api/local/models/select``, ``LLM_MODEL`` is
the desk model and ``ensure_llm_desk_choice`` refreshes the row on startup.
If the table is missing (migration not applied) we fall back to env.

Per-user horsepower (``llm_user_alloc``) layers on top: a user with no row, or
with ``horsepower = desk``, inherits the desk choice. A granted user's
``primary`` slot overrides it; ``secondary`` is an optional second agent (the
dashboard narrative uses it when set, else primary). A missing alloc table
also means "desk default".

Secrets: ``LlmTarget.api_key`` is excluded from ``repr`` so it can never end
up in a log line or exception message by accident.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.config import Settings
from app.models.llm import (
    HORSEPOWER_DESK,
    PROVIDER_LOCAL,
    PROVIDER_ZDR,
    LlmDeskChoice,
    LlmUserAlloc,
)

if TYPE_CHECKING:
    from app.models.user import User

Slot = Literal["primary", "secondary"]
SLOT_PRIMARY: Slot = "primary"
SLOT_SECONDARY: Slot = "secondary"

logger = logging.getLogger(__name__)

DESK_CHOICE_ROW_ID = 1
DEFAULT_LOCAL_MODEL = "llama3.2"


@dataclass(frozen=True)
class LlmTarget:
    """Everything needed to call one OpenAI-compatible endpoint (no PHI)."""

    provider: str
    base_url: str
    model: str
    timeout_seconds: float
    api_key: str = field(default="", repr=False)
    from_desk_choice: bool = False

    @property
    def configured(self) -> bool:
        return bool(self.base_url.strip() and self.model.strip())

    @property
    def is_zdr(self) -> bool:
        return self.provider == PROVIDER_ZDR

    def chat_completions_url(self) -> str:
        return f"{normalize_openai_base(self.base_url)}/chat/completions"


def normalize_openai_base(base_url: str) -> str:
    """Return the /v1-style root without a trailing slash or pasted endpoint path."""
    base = base_url.strip().rstrip("/")
    for suffix in ("/chat/completions", "/completions"):
        if base.lower().endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    return base


def env_local_target(settings: Settings, model: str | None = None) -> LlmTarget:
    """Local (LLM_BASE_URL) target; ``model`` overrides LLM_MODEL when given."""
    chosen = (model if model is not None else settings.llm_model).strip()
    return LlmTarget(
        provider=PROVIDER_LOCAL,
        base_url=settings.llm_base_url.strip(),
        model=chosen,
        timeout_seconds=settings.llm_timeout_seconds,
        api_key=settings.llm_api_key.strip(),
        from_desk_choice=model is not None,
    )


def zdr_target(settings: Settings, model: str | None = None) -> LlmTarget:
    """ZDR hosted target. ``base_url`` is blank unless ZDR is fully configured.

    Blanking the URL when ``zdr_configured`` is False makes ``configured`` False,
    so callers fail closed (503 ``zdr_unconfigured``) instead of sending a
    request to a half-configured or plaintext remote endpoint.
    """
    chosen = (model or settings.llm_zdr_model).strip()
    base = settings.llm_zdr_base_url.strip() if settings.zdr_configured else ""
    return LlmTarget(
        provider=PROVIDER_ZDR,
        base_url=base,
        model=chosen,
        timeout_seconds=settings.llm_timeout_seconds,
        api_key=settings.llm_zdr_api_key.strip(),
        from_desk_choice=model is not None,
    )


def get_desk_choice(db: Session | None) -> LlmDeskChoice | None:
    """Return the persisted choice row, or None if absent / table not migrated."""
    if db is None:
        return None
    try:
        return db.get(LlmDeskChoice, DESK_CHOICE_ROW_ID)
    except SQLAlchemyError as exc:
        logger.warning("llm_desk_choice unavailable (%s); using env LLM settings", type(exc).__name__)
        db.rollback()
        return None


def get_user_alloc(db: Session | None, user_id: int | None) -> LlmUserAlloc | None:
    """Return the user's horsepower row, or None (desk default / table not migrated)."""
    if db is None or user_id is None:
        return None
    try:
        return db.get(LlmUserAlloc, user_id)
    except SQLAlchemyError as exc:
        logger.warning("llm_user_alloc unavailable (%s); using desk choice", type(exc).__name__)
        db.rollback()
        return None


def target_for(settings: Settings, provider: str, model: str) -> LlmTarget:
    """Target for an explicit provider/model pair (keys come from settings only)."""
    if provider == PROVIDER_ZDR:
        return zdr_target(settings, model.strip() or None)
    return env_local_target(settings, model.strip() or None)


def resolve_llm_target(
    db: Session | None,
    settings: Settings,
    user: "User | None" = None,
    slot: Slot = SLOT_PRIMARY,
) -> LlmTarget:
    """Active target for ``user``'s ``slot``.

    No user, no alloc row, or ``desk`` horsepower -> the desk choice (DB row over
    env). ``secondary`` falls back to the user's primary when no second agent is set.
    """
    alloc = get_user_alloc(db, user.id if user is not None else None)
    if alloc is not None and alloc.horsepower != HORSEPOWER_DESK:
        if slot == SLOT_SECONDARY and alloc.secondary_provider and alloc.secondary_model:
            return target_for(settings, alloc.secondary_provider, alloc.secondary_model)
        if alloc.primary_provider and alloc.primary_model:
            return target_for(settings, alloc.primary_provider, alloc.primary_model)
    return resolve_desk_target(db, settings)


def resolve_desk_target(db: Session | None, settings: Settings) -> LlmTarget:
    """Desk-wide target: admin-pinned DB choice, else env LLM_* settings."""
    choice = get_desk_choice(db)
    if choice is None:
        return env_local_target(settings)
    if not getattr(choice, "admin_set", False):
        return env_local_target(settings)
    model = (choice.model or "").strip()
    if choice.provider == PROVIDER_ZDR:
        return zdr_target(settings, model or None)
    if not model:
        return env_local_target(settings)
    return env_local_target(settings, model)


def settings_for_local_model(settings: Settings, model: str) -> Settings:
    """Copy of settings whose LLM_MODEL is the selected local model (no env re-read)."""
    if settings.llm_model == model:
        return settings
    return settings.model_copy(update={"llm_model": model})


def ensure_llm_desk_choice(db: Session, settings: Settings) -> LlmDeskChoice:
    """Insert or refresh the singleton from env until an admin pins a model."""
    env_model = settings.llm_model.strip() or DEFAULT_LOCAL_MODEL
    row = db.get(LlmDeskChoice, DESK_CHOICE_ROW_ID)
    if row is None:
        row = LlmDeskChoice(
            id=DESK_CHOICE_ROW_ID,
            provider=PROVIDER_LOCAL,
            model=env_model,
            admin_set=False,
            updated_at=utc_now(),
        )
        db.add(row)
        db.flush()
        return row
    if not getattr(row, "admin_set", False):
        row.provider = PROVIDER_LOCAL
        row.model = env_model
        row.updated_at = utc_now()
        db.flush()
    return row


def set_llm_desk_choice(db: Session, *, provider: str, model: str) -> None:
    """Upsert the singleton as an admin pin (race-safe on SQLite). Caller commits."""
    stmt = sqlite_insert(LlmDeskChoice).values(
        id=DESK_CHOICE_ROW_ID,
        provider=provider,
        model=model,
        admin_set=True,
        updated_at=utc_now(),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[LlmDeskChoice.id],
        set_={
            "provider": stmt.excluded.provider,
            "model": stmt.excluded.model,
            "admin_set": True,
            "updated_at": stmt.excluded.updated_at,
        },
    )
    db.execute(stmt)
    db.expire_all()
