"""Pydantic schemas for claim activities and revisions."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


ActivityTypeLiteral = Literal["Call", "Email", "Chat", "Note"]


def _strip_note(value):
    """Trim before the length check so a whitespace-only note is 422, not an empty note."""
    return value.strip() if isinstance(value, str) else value


class ActivityCreate(BaseModel):
    """Payload for adding a manual activity to a claim (author stamped from current_user)."""

    type: ActivityTypeLiteral
    note: str = Field(min_length=1, max_length=5000)
    activity_date: date | None = None

    _trim_note = field_validator("note", mode="before")(_strip_note)


class ActivityUpdate(BaseModel):
    """Payload for editing an activity (creates an ActivityRevision)."""

    type: ActivityTypeLiteral | None = None
    note: str | None = Field(default=None, min_length=1, max_length=5000)
    activity_date: date | None = None
    edit_reason: str | None = Field(default=None, max_length=512)

    _trim_note = field_validator("note", mode="before")(_strip_note)


class ActivityRevisionOut(BaseModel):
    """Immutable activity edit history entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    edited_by_user_id: int
    previous_type: str
    new_type: str
    previous_note: str
    new_note: str
    previous_activity_date: date
    new_activity_date: date
    edit_reason: str | None
    edited_at: datetime


class ActivityOut(BaseModel):
    """Claim activity with optional edit revision trail."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_id: int
    user_id: int | None
    author_name: str
    activity_date: date
    type: str
    note: str
    source: str
    created_at: datetime
    updated_at: datetime
    revisions: list[ActivityRevisionOut] = []
