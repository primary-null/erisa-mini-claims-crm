"""Injectable clock helpers for deterministic deadline calculations."""

from datetime import UTC, date, datetime
from functools import lru_cache
from zoneinfo import ZoneInfo

from app.core.config import get_settings


def utc_now() -> datetime:
    """Return current naive UTC datetime for portable SQLite/SQLAlchemy storage."""
    return datetime.now(UTC).replace(tzinfo=None)


@lru_cache
def _zone(name: str) -> ZoneInfo:
    return ZoneInfo(name)


def business_today(now: datetime | None = None, tz_name: str | None = None) -> date:
    """Return the calendar date in the business time zone (``BUSINESS_TZ``).

    ``now`` is an instant; a naive value is taken as UTC. Appeal deadlines are
    calendar days in Plano, TX, so 01:00Z on Dec 8 is still Dec 7 locally.
    """
    zone = _zone(tz_name or get_settings().business_tz)
    instant = now if now is not None else datetime.now(UTC)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=UTC)
    return instant.astimezone(zone).date()


def get_today() -> date:
    """Dependency returning the current business date (overrideable in tests)."""
    return business_today()
