"""Dirty amount and date cells must become row-level issues, never wrong cash or a 500."""

from datetime import date

import pytest
from sqlalchemy import select

from app.models.account import Account
from app.models.claim import Claim
from app.models.importing import ImportIssue
from app.models.payment import Payment
from app.services.importer import CsvInput, import_csv_inputs
from app.services.normalization import (
    MAX_ABS_AMOUNT_CENTS,
    evaluate_denial_received_and_deadline,
    parse_currency_cents,
)

CLAIMS_HEADER = (
    "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
    "expected_amount,denial_date,denial_received_date,denial_reason,status,next_follow_up,created_at"
)
PAYMENTS_HEADER = "account_id,claim_number,payment_date,amount,reference"


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("1,234.56", 123456),
        ("12,345", 1234500),
        ("$1,234,567.89", 123456789),
        ("-1,000", -100000),
        ("(1,000.00)", -100000),
        ("999", 99900),
        ("100000000000", 10**13),
    ],
)
def test_thousands_separators_in_groups_of_three_are_accepted(raw, cents):
    assert parse_currency_cents(raw) == cents


@pytest.mark.parametrize(
    "raw",
    [
        "12,34",  # European decimal comma: must not become $1,234.00
        "1,23",
        "1,2345",
        "1234,567",
        ",123",
        "1,,234",
        "1,234,56",
        "1,23,456",
        "12,34.00",
    ],
)
def test_comma_not_in_thousands_groups_is_rejected(raw):
    with pytest.raises(ValueError):
        parse_currency_cents(raw)


@pytest.mark.parametrize(
    "raw",
    [
        "100000000000.01",
        "-100000000000.01",
        "99999999999999999999999",
        "9223372036854775808",
        "1" * 40,
        "100,000,000,000.004",
        "100000000000.00000000000000001",
        "$" + "9" * 60 + ".99",
    ],
)
def test_amounts_beyond_the_maximum_are_rejected(raw):
    with pytest.raises(ValueError):
        parse_currency_cents(raw)
    assert MAX_ABS_AMOUNT_CENTS == 10**13


def test_far_future_denial_received_date_is_a_bad_date_not_an_overflow():
    assert evaluate_denial_received_and_deadline("9999-12-31") == (None, None, True)
    assert evaluate_denial_received_and_deadline("9999-07-05") == (None, None, True)
    # The last date whose deadline still fits is kept.
    received, deadline, invalid = evaluate_denial_received_and_deadline("9999-07-04")
    assert (received, deadline, invalid) == (date(9999, 7, 4), date(9999, 12, 31), False)


def _seed_account(db) -> None:
    db.add(Account(id="H01", hospital_name="Hospital H01", city="Town", state="TX"))
    db.commit()


def _issues(db, batch_id: int) -> list[ImportIssue]:
    return list(db.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch_id)))


def test_dirty_payment_amounts_are_rejected_per_row(db):
    _seed_account(db)
    payments = (
        f"{PAYMENTS_HEADER}\n"
        "H01,100,2026-11-01,\"12,34\",PMT-COMMA\n"
        "H01,100,2026-11-01,99999999999999999999999,PMT-HUGE\n"
        "H01,100,2026-11-01,\"1,234.56\",PMT-OK\n"
    ).encode("utf-8")
    batch = import_csv_inputs(
        db,
        [CsvInput(category="payments", filename="payments.csv", content=payments)],
        source="cli",
    )
    assert batch.status == "completed"
    assert batch.summary["payments_rejected"] == 2
    stored = {p.reference_normalized: p.amount_cents for p in db.scalars(select(Payment))}
    assert stored == {"PMT-OK": 123456}
    rejected = {i.entity_key for i in _issues(db, batch.id) if i.code == "INVALID_PAYMENT_AMOUNT"}
    assert rejected == {"H01/100/PMT-COMMA", "H01/100/PMT-HUGE"}


def test_dirty_claim_amounts_and_far_future_dates_keep_the_claim(db):
    _seed_account(db)
    claims = (
        f"{CLAIMS_HEADER}\n"
        "H01,C1,PT-1,Payer A,2026-09-01,\"12,34\",99999999999999999999999,2026-10-01,"
        "9999-12-31,Coding,New,2026-12-15,2026-12-01T00:00:00Z\n"
        "H01,C2,PT-2,Payer A,2026-09-01,\"1,234.56\",\"1,000\",2026-10-01,"
        "2026-10-05,Coding,New,2026-12-15,2026-12-01T00:00:00Z\n"
    ).encode("utf-8")
    batch = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="claims.csv", content=claims)],
        source="cli",
    )
    assert batch.status == "completed"
    assert batch.summary["claims_inserted"] == 2

    dirty = db.scalar(select(Claim).where(Claim.normalized_claim_number == "C1"))
    assert dirty.billed_amount_cents == 0
    assert dirty.expected_amount_cents == 0
    assert dirty.denial_received_date is None
    assert dirty.appeal_deadline is None
    assert "INVALID_AMOUNT" in dirty.data_quality_flags
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in dirty.data_quality_flags

    clean = db.scalar(select(Claim).where(Claim.normalized_claim_number == "C2"))
    assert clean.billed_amount_cents == 123456
    assert clean.expected_amount_cents == 100000
    assert clean.appeal_deadline == date(2027, 4, 3)


def test_far_future_resend_keeps_the_stored_denial_date(db):
    _seed_account(db)
    first = (
        f"{CLAIMS_HEADER}\n"
        "H01,C1,PT-1,Payer A,2026-09-01,$100,$80,2026-10-01,"
        "2026-10-05,Coding,New,2026-12-15,2026-12-01T00:00:00Z\n"
    ).encode("utf-8")
    second = first.replace(b"2026-10-05", b"9999-12-31").replace(
        b"2026-12-01T00:00:00Z", b"2026-12-02T00:00:00Z"
    )
    import_csv_inputs(
        db, [CsvInput(category="claims", filename="claims.csv", content=first)], source="cli"
    )
    batch = import_csv_inputs(
        db, [CsvInput(category="claims", filename="claims.csv", content=second)], source="cli"
    )
    assert batch.status == "completed"
    claim = db.scalar(select(Claim).where(Claim.normalized_claim_number == "C1"))
    assert claim.denial_received_date == date(2026, 10, 5)
    assert claim.appeal_deadline == date(2027, 4, 3)
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in claim.data_quality_flags


@pytest.mark.parametrize("amount", ["9223372036854775808", "1" * 40])
def test_api_upload_with_out_of_range_amount_is_not_a_500(auth_client, db, amount):
    _seed_account(db)
    payments = (
        f"{PAYMENTS_HEADER}\nH01,100,2026-11-01,{amount},PMT-HUGE\n"
    ).encode("utf-8")
    resp = auth_client.post(
        "/api/imports",
        files=[("files", ("payments.csv", payments, "text/csv"))],
    )
    assert resp.status_code == 200, resp.text
    assert db.scalar(select(Payment.id)) is None
