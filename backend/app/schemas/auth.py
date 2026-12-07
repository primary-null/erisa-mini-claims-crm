"""Authentication request and response schemas."""

from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from app.schemas.llm_alloc import LlmAllocOut, LlmSelfAllocIn

DeskSurface = Literal["work-queue", "dashboard", "import"]


class LoginRequest(BaseModel):
    """Email + password payload for login."""

    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=255)


class DeskPlanOut(BaseModel):
    """Software plan for this local CRM. Recovery is the paid-shape tier."""

    key: str
    label: str
    can_upgrade: bool


class DeskLayout(BaseModel):
    """Default split-desk pairing: two different surfaces, left and right."""

    model_config = ConfigDict(extra="forbid")

    left: DeskSurface
    right: DeskSurface

    @model_validator(mode="after")
    def _distinct_panes(self) -> "DeskLayout":
        if self.left == self.right:
            raise ValueError("left and right must be different surfaces")
        return self


def coerce_stored_desk_layout(value: Any) -> DeskLayout | None:
    """Read a stored pairing leniently: anything malformed reads as unset (null)."""
    if value is None or isinstance(value, DeskLayout):
        return value
    try:
        return DeskLayout.model_validate(value)
    except ValidationError:
        return None


TourStatus = Literal["unseen", "later", "done", "skipped"]
GuideArea = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,31}$")]


class GuideState(BaseModel):
    """Progress through the in-app guide.

    ``tour``: ``unseen`` (never offered), ``later`` (offer again next sign-in),
    ``done`` or ``skipped`` (never offered again; replay from the help menu).
    ``seen``: areas whose first-visit tip has already been shown.
    """

    model_config = ConfigDict(extra="forbid")

    tour: TourStatus = "unseen"
    seen: list[GuideArea] = Field(default_factory=list, max_length=32)

    @field_validator("seen")
    @classmethod
    def _dedupe(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


def coerce_stored_guide(value: Any) -> GuideState:
    """Read stored guide progress leniently: NULL or malformed reads as a fresh start."""
    if isinstance(value, GuideState):
        return value
    if value is None:
        return GuideState()
    try:
        return GuideState.model_validate(value)
    except ValidationError:
        return GuideState()


class UserOut(BaseModel):
    """Public user representation (never includes password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: str
    desk_layout: DeskLayout | None = None
    guide: GuideState = Field(default_factory=GuideState)
    # Per-user LLM horsepower grant; null means desk default. Filled by the
    # route (not an ORM attribute) so a missing table never breaks sign-in.
    llm_alloc: LlmAllocOut | None = None

    @field_validator("desk_layout", mode="before")
    @classmethod
    def _lenient_layout(cls, value: Any) -> DeskLayout | None:
        return coerce_stored_desk_layout(value)

    @field_validator("guide", mode="before")
    @classmethod
    def _lenient_guide(cls, value: Any) -> GuideState:
        return coerce_stored_guide(value)


class MeUpdate(BaseModel):
    """Signed-in user's own preferences.

    ``desk_layout``: omitted leaves it unchanged, null clears it.
    ``llm_alloc``: pick your own primary within the grant you already have;
    changing horsepower is admin-only (403).
    ``guide``: replaces your tour and tip progress; null resets it so the tour
    is offered again and every first-visit tip shows once more.
    """

    model_config = ConfigDict(extra="forbid")

    desk_layout: DeskLayout | None = None
    llm_alloc: LlmSelfAllocIn | None = None
    guide: GuideState | None = None

    @model_validator(mode="after")
    def _something_to_update(self) -> "MeUpdate":
        if not self.model_fields_set & {"desk_layout", "llm_alloc", "guide"}:
            raise ValueError("Send desk_layout, llm_alloc and/or guide.")
        return self


class AuthResponse(BaseModel):
    """Login and /me response envelope."""

    user: UserOut
    plan: DeskPlanOut
