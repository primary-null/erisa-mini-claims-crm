"""Injectable clock helpers for deterministic deadline calculations."""

from datetime import UTC, date, datetime


def utc_now() -> datetime:
    """Return current naive UTC datetime for portable SQLite/SQLAlchemy storage."""
    return datetime.now(UTC).replace(tzinfo=None)


def get_today() -> date:
    """Dependency returning the current business date (overrideable in tests)."""
    return datetime.now(UTC).date()
