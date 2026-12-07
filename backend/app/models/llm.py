"""Persisted LLM model catalog and the desk's selected provider/model.

No prompts, completions, or claim data are ever stored here: only model
metadata reported by Ollama ``/api/tags`` (or the configured ZDR model name)
and the admin's current choice.
"""

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utc_now
from app.db.base import Base

PROVIDER_LOCAL = "local"
PROVIDER_ZDR = "zdr"
PROVIDERS = (PROVIDER_LOCAL, PROVIDER_ZDR)

TIER_COMPACT = "compact"
TIER_WORK = "work"
TIER_BULK = "bulk"
TIERS = (TIER_COMPACT, TIER_WORK, TIER_BULK)

HORSEPOWER_DESK = "desk"
HORSEPOWER_WORK = "work"
HORSEPOWER_BULK = "bulk"
HORSEPOWER_ZDR = "zdr"
HORSEPOWERS = (HORSEPOWER_DESK, HORSEPOWER_WORK, HORSEPOWER_BULK, HORSEPOWER_ZDR)

ICON_CPU = "cpu"
ICON_GPU = "gpu"
ICON_CLOUD = "cloud"


class LlmModelCatalog(Base):
    """One row per known model. Local rows survive Ollama restarts/outages."""

    __tablename__ = "llm_model_catalog"
    __table_args__ = (
        UniqueConstraint("source", "name", name="uq_llm_model_catalog_source_name"),
        CheckConstraint("source IN ('local', 'zdr')", name="ck_llm_model_catalog_source"),
        CheckConstraint(
            "tier IN ('compact', 'work', 'bulk')", name="ck_llm_model_catalog_tier"
        ),
        CheckConstraint(
            "icon_hint IN ('cpu', 'gpu', 'cloud')", name="ck_llm_model_catalog_icon_hint"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    tier: Mapped[str] = mapped_column(String(16), nullable=False)
    parameter_size: Mapped[str | None] = mapped_column(String(32), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    family: Mapped[str | None] = mapped_column(String(64), nullable=True)
    fits_vram_hint: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    icon_hint: Mapped[str] = mapped_column(String(16), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
    details_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class LlmDeskChoice(Base):
    """Single row (id=1): which provider/model the desk's AI routes use.

    Env ``LLM_MODEL`` seeds and refreshes this row until an admin pins it
    with ``POST /api/local/models/select`` (``admin_set``). After that the
    stored choice wins over later ``.env`` edits.
    """

    __tablename__ = "llm_desk_choice"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_llm_desk_choice_singleton"),
        CheckConstraint("provider IN ('local', 'zdr')", name="ck_llm_desk_choice_provider"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(String(16), nullable=False, default=PROVIDER_LOCAL)
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    admin_set: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)


class LlmUserAlloc(Base):
    """Per-user LLM horsepower grant (admin-chosen; rank is only a hint).

    No row means the desk default: the user inherits ``llm_desk_choice``.
    ``primary_*`` NULL also inherits the desk choice; ``secondary_*`` NULL means
    no second agent. Only provider/model names live here, never keys or URLs.
    """

    __tablename__ = "llm_user_alloc"
    __table_args__ = (
        CheckConstraint(
            "horsepower IN ('desk', 'work', 'bulk', 'zdr')", name="ck_llm_user_alloc_horsepower"
        ),
        CheckConstraint(
            "primary_provider IS NULL OR primary_provider IN ('local', 'zdr')",
            name="ck_llm_user_alloc_primary_provider",
        ),
        CheckConstraint(
            "secondary_provider IS NULL OR secondary_provider IN ('local', 'zdr')",
            name="ck_llm_user_alloc_secondary_provider",
        ),
    )

    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    horsepower: Mapped[str] = mapped_column(String(16), nullable=False, default=HORSEPOWER_DESK)
    primary_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    primary_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    secondary_provider: Mapped[str | None] = mapped_column(String(16), nullable=True)
    secondary_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utc_now)
