"""'Today' is a calendar date in the business time zone (Plano, TX), not UTC."""

from datetime import UTC, date, datetime

import pytest

from app.core.clock import business_today, get_today
from app.core.config import Settings


def test_evening_central_is_still_the_same_business_day():
    # 7:00pm CST on Dec 7 is 01:00Z on Dec 8.
    assert business_today(datetime(2026, 12, 8, 1, 0, tzinfo=UTC)) == date(2026, 12, 7)


def test_business_day_rolls_over_at_central_midnight():
    assert business_today(datetime(2026, 12, 8, 5, 59, tzinfo=UTC)) == date(2026, 12, 7)
    assert business_today(datetime(2026, 12, 8, 6, 0, tzinfo=UTC)) == date(2026, 12, 8)


def test_daylight_saving_offset_is_applied():
    # CDT (UTC-5): midnight local is 05:00Z.
    assert business_today(datetime(2026, 7, 8, 4, 59, tzinfo=UTC)) == date(2026, 7, 7)
    assert business_today(datetime(2026, 7, 8, 5, 0, tzinfo=UTC)) == date(2026, 7, 8)


def test_naive_instant_is_treated_as_utc():
    assert business_today(datetime(2026, 12, 8, 1, 0)) == date(2026, 12, 7)


def test_zone_is_configurable():
    instant = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)
    assert business_today(instant, tz_name="UTC") == date(2026, 12, 8)
    assert business_today(instant, tz_name="Asia/Tokyo") == date(2026, 12, 8)


def test_default_zone_is_chicago_and_bad_zone_is_rejected():
    assert Settings().business_tz == "America/Chicago"
    with pytest.raises(ValueError, match="BUSINESS_TZ"):
        Settings(business_tz="Mars/Olympus_Mons")


def test_get_today_uses_business_zone(monkeypatch):
    import app.core.clock as clock

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 8, 1, 0, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(clock, "datetime", FrozenDatetime)
    assert get_today() == date(2026, 12, 7)


def test_last_appeal_day_is_not_expired_in_the_evening(auth_client, app_instance, db):
    """A claim whose appeal deadline is 'today' (Central) stays open after 6pm local."""
    from sqlalchemy import select

    from app.models.claim import Claim
    from app.services.importer import import_directory
    from tests.conftest import DATA_DIR

    import_directory(db, DATA_DIR, source="cli")
    db.commit()
    claim = db.scalar(select(Claim).where(Claim.appeal_deadline.is_not(None)).limit(1))
    assert claim is not None

    evening_utc = datetime(2026, 12, 8, 1, 0, tzinfo=UTC)  # 7pm CST Dec 7
    business_date = business_today(evening_utc)
    claim.appeal_deadline = business_date
    db.commit()

    app_instance.dependency_overrides[get_today] = lambda: business_today(evening_utc)
    detail = auth_client.get(f"/api/claims/{claim.id}")
    assert detail.status_code == 200
    assert detail.json()["days_until_deadline"] == 0
