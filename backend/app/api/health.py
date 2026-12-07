"""Liveness and readiness probes."""

from functools import lru_cache
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db

router = APIRouter(tags=["health"])


@lru_cache
def _migration_heads() -> frozenset[str]:
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    return frozenset(scripts.get_heads())


def _health_payload(db: Session, settings: Settings) -> dict[str, str | bool]:
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except SQLAlchemyError:
        db_ok = False

    schema_current = False
    if db_ok:
        try:
            revisions = MigrationContext.configure(db.connection()).get_current_heads()
            schema_current = bool(revisions) and frozenset(revisions) == _migration_heads()
        except SQLAlchemyError:
            pass

    return {
        "status": "ok" if db_ok else "degraded",
        "db_ok": db_ok,
        "llm_configured": settings.llm_configured,
        "schema_current": schema_current,
    }


@router.get("/health")
def health_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str | bool]:
    """Report diagnostics while the HTTP process is alive."""
    return _health_payload(db, settings)


@router.get("/health/ready")
def readiness_check(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    payload = _health_payload(db, settings)
    ready = payload["db_ok"] and payload["schema_current"]
    payload["status"] = "ok" if ready else "degraded"
    code = status.HTTP_200_OK if ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=code, content=payload)
