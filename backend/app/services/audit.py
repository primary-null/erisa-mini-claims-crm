"""Audit logging helper that enforces zero PHI storage."""

from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.phi import scrub_phi
from app.models.audit import AuditLog

_FORBIDDEN_AUDIT_KEYS = frozenset({"patient_ref", "note", "previous_note", "new_note", "dob", "ssn", "email", "phone"})


def _sanitize_details(details: dict | None) -> dict | None:
    if details is None:
        return None
    clean: dict = {}
    for key, value in details.items():
        if key.lower() in _FORBIDDEN_AUDIT_KEYS:
            continue
        if isinstance(value, str):
            clean[key] = scrub_phi(value)
        elif isinstance(value, dict):
            clean[key] = _sanitize_details(value)
        else:
            clean[key] = value
    return clean


def record_audit_log(
    db: Session,
    *,
    user_id: int | None,
    action: str,
    entity_type: str | None = None,
    entity_id: str | int | None = None,
    details: dict | None = None,
) -> AuditLog:
    """Append a zero-PHI audit log record to the current DB session."""
    entry = AuditLog(
        user_id=user_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        details=_sanitize_details(details),
        created_at=utc_now(),
    )
    db.add(entry)
    return entry
