"""A later claim file never erases a stored date with a blank or garbage cell."""

from datetime import date, timedelta

from sqlalchemy import select

from app.models.claim import Claim
from app.services.importer import CsvInput, import_csv_inputs
from app.services.normalization import APPEAL_WINDOW_DAYS

_HEADER = (
    "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
    "expected_amount,denial_date,denial_received_date,denial_reason,status,"
    "next_follow_up,created_at\n"
)


def _row(
    *,
    dos: str = "2026-09-01",
    denial: str = "2026-10-01",
    drd: str = "2026-10-15",
    follow_up: str = "2026-12-15",
    created: str = "2026-12-01T12:00:00Z",
) -> str:
    return (
        f"H01,KEEP1,PT-KEEP,Pioneer Mutual Health,{dos},$100.00,$80.00,{denial},{drd},"
        f"Coding mismatch,New,{follow_up},{created}\n"
    )


def _import(db, name: str, body: str):
    return import_csv_inputs(
        db,
        [CsvInput(category="claims", filename=name, content=(_HEADER + body).encode("utf-8"))],
        source="cli",
    )


def _claim(db) -> Claim:
    db.expire_all()
    return db.scalar(select(Claim).where(Claim.normalized_claim_number == "KEEP1"))


def test_blank_date_cells_keep_stored_dates_without_version_bump(db):
    _import(db, "week1.csv", _row())
    first = _claim(db)
    version = first.version
    expected_deadline = date(2026, 10, 15) + timedelta(days=APPEAL_WINDOW_DAYS)
    assert first.appeal_deadline == expected_deadline

    batch = _import(
        db,
        "week2.csv",
        _row(dos="", denial="", drd="", follow_up="", created="2026-12-02T12:00:00Z"),
    )
    claim = _claim(db)
    assert claim.date_of_service == date(2026, 9, 1)
    assert claim.denial_date == date(2026, 10, 1)
    assert claim.denial_received_date == date(2026, 10, 15)
    assert claim.appeal_deadline == expected_deadline
    assert claim.next_follow_up == date(2026, 12, 15)
    # Only source_created_at moved; blank cells alone do not count as a change...
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" not in claim.data_quality_flags
    assert "INVALID_DATE_OF_SERVICE" not in claim.data_quality_flags
    assert batch.summary["claims_updated"] == 1

    # ...so a blank re-send with the same created_at is a true no-op.
    again = _import(
        db,
        "week2-resend.csv",
        _row(dos="", denial="", drd="", follow_up="", created="2026-12-02T12:00:00Z"),
    )
    assert again.summary["claims_changed"] == 0
    assert _claim(db).version == version + 1  # bumped once, by the newer created_at only


def test_blank_cells_with_same_created_at_do_not_bump_version(db):
    _import(db, "week1.csv", _row())
    version = _claim(db).version
    batch = _import(db, "resend.csv", _row(dos="", denial="", drd="", follow_up=""))
    assert batch.summary["claims_changed"] == 0
    claim = _claim(db)
    assert claim.version == version
    assert claim.date_of_service == date(2026, 9, 1)
    assert claim.denial_received_date == date(2026, 10, 15)


def test_unparseable_date_cells_keep_stored_dates_and_flag(db):
    _import(db, "week1.csv", _row())
    version = _claim(db).version
    batch = _import(
        db,
        "week2.csv",
        _row(dos="not-a-date", denial="2026-13-40", drd="n/a", follow_up="soon"),
    )
    claim = _claim(db)
    assert claim.date_of_service == date(2026, 9, 1)
    assert claim.denial_date == date(2026, 10, 1)
    assert claim.denial_received_date == date(2026, 10, 15)
    assert claim.appeal_deadline == date(2026, 10, 15) + timedelta(days=APPEAL_WINDOW_DAYS)
    assert claim.next_follow_up == date(2026, 12, 15)
    for flag in (
        "INVALID_DATE_OF_SERVICE",
        "INVALID_DENIAL_DATE",
        "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE",
        "INVALID_NEXT_FOLLOW_UP",
    ):
        assert flag in claim.data_quality_flags
    assert batch.summary["claims_changed"] == 0
    assert claim.version == version


def test_sentinel_denial_received_date_on_update_keeps_stored_date(db):
    _import(db, "week1.csv", _row())
    _import(db, "week2.csv", _row(drd="1900-01-01", created="2026-12-02T12:00:00Z"))
    claim = _claim(db)
    assert claim.denial_received_date == date(2026, 10, 15)
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in claim.data_quality_flags


def test_valid_new_date_still_replaces_stored_date(db):
    _import(db, "week1.csv", _row())
    _import(db, "week2.csv", _row(drd="2026-11-01", created="2026-12-02T12:00:00Z"))
    claim = _claim(db)
    assert claim.denial_received_date == date(2026, 11, 1)
    assert claim.appeal_deadline == date(2026, 11, 1) + timedelta(days=APPEAL_WINDOW_DAYS)


def test_new_claim_with_blank_dates_still_stores_null_and_flags(db):
    _import(db, "week1.csv", _row(dos="", drd="", follow_up="garbage"))
    claim = _claim(db)
    assert claim.date_of_service is None
    assert claim.denial_received_date is None
    assert claim.appeal_deadline is None
    assert claim.next_follow_up is None
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in claim.data_quality_flags
    assert "INVALID_NEXT_FOLLOW_UP" in claim.data_quality_flags
