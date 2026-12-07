"""Admin back-office response schemas."""

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.auth import DeskLayout, DeskPlanOut, coerce_stored_desk_layout
from app.schemas.llm_alloc import LlmAllocIn, LlmAllocOut


class AdminUserOut(BaseModel):
    """Desk user as shown in the admin portal (never a password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    desk_layout: DeskLayout | None = None
    llm_alloc: LlmAllocOut | None = None  # null means desk default

    @field_validator("desk_layout", mode="before")
    @classmethod
    def _lenient_layout(cls, value: Any) -> DeskLayout | None:
        return coerce_stored_desk_layout(value)


class AdminOverviewOut(BaseModel):
    """Back-office snapshot: who can sign in."""

    users: list[AdminUserOut]
    analyst_count: int
    lead_count: int
    admin_count: int
    plan: DeskPlanOut


class AdminUserUpdate(BaseModel):
    """Promote, deactivate, or set a desk user's default split-desk pairing.

    ``desk_layout`` omitted leaves the pairing unchanged; explicit ``null`` clears it.
    ``llm_alloc`` omitted leaves the LLM grant unchanged; ``null`` resets to desk
    default; an object replaces the whole grant.
    """

    role: str | None = Field(default=None, max_length=32)
    is_active: bool | None = None
    desk_layout: DeskLayout | None = None
    llm_alloc: LlmAllocIn | None = None
