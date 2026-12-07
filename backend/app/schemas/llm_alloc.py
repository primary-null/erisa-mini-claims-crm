"""Per-user LLM horsepower grant schemas. Provider/model names only, never keys or URLs."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Horsepower = Literal["desk", "work", "bulk", "zdr"]
Provider = Literal["local", "zdr"]


class LlmSlotIn(BaseModel):
    """One agent slot: which provider/model to call."""

    model_config = ConfigDict(extra="forbid")

    provider: Provider
    model: str = Field(default="", max_length=200)


class LlmSlotOut(BaseModel):
    provider: Provider
    model: str


class LlmAllocIn(BaseModel):
    """Admin grant. Replaces the whole allocation; omitted slots mean null.

    ``primary`` null inherits the desk choice. ``secondary`` null means no
    second agent; it is rejected on ``desk`` horsepower.
    """

    model_config = ConfigDict(extra="forbid")

    horsepower: Horsepower
    primary: LlmSlotIn | None = None
    secondary: LlmSlotIn | None = None


class LlmSelfAllocIn(BaseModel):
    """What a signed-in user may change on themselves: primary within their grant.

    ``horsepower`` is accepted only when it equals the current grant (so a
    client can echo it back); any other value is 403. ``secondary`` is admin-only.
    """

    model_config = ConfigDict(extra="forbid")

    horsepower: Horsepower | None = None
    primary: LlmSlotIn | None = None


class LlmAllocOut(BaseModel):
    """A user's grant. On ``UserOut``/``AdminUserOut``, null means desk default."""

    horsepower: Horsepower
    primary: LlmSlotOut | None = None
    secondary: LlmSlotOut | None = None
