"""Pydantic schemas for read-only AI claim summary and dashboard narrative."""

from datetime import datetime

from pydantic import BaseModel


class DashboardNarrativeRequest(BaseModel):
    """Optional request body for POST /api/dashboard/ai-narrative."""

    month: str | None = None


class ClaimAiSummaryOut(BaseModel):
    """Read-only AI summary for a single claim."""

    claim_id: int
    summary: str
    bullets: list[str]
    next_steps: list[str]
    verified_status: str
    verified_paid_amount_cents: int
    verified_paid_amount_usd: str
    remaining_owed_cents: int
    phi_redacted: bool = True
    read_only: bool = True
    model: str
    generated_at: datetime


class DashboardAiNarrativeOut(BaseModel):
    """Read-only AI executive narrative for recovery dashboard."""

    month: str
    narrative: str
    highlights: list[str]
    phi_redacted: bool = True
    read_only: bool = True
    model: str
    generated_at: datetime
