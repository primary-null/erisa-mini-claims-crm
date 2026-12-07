"""Pydantic schemas for CSV import responses and issues."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ImportIssueOut(BaseModel):
    """Single row-level import anomaly or warning."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    file_name: str
    row_number: int | None
    severity: str
    code: str
    entity_key: str | None
    message: str


class ImportBatchOut(BaseModel):
    """Summary returned by CSV import endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    status: str
    files_processed: list[str]
    summary: dict
    created_at: datetime
    issues: list[ImportIssueOut] = []


class ImportDirRequest(BaseModel):
    """Optional directory path for POST /api/imports/dir."""

    path: str | None = None
