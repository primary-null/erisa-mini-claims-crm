"""Tests for recovery dashboard month boundaries, year rollover, validation, and held payments."""

from datetime import date

import pytest
from sqlalchemy import select

from app.core.clock import get_today
from app.models.payment import Payment
from app.services.importer import CsvInput, import_csv_inputs

_ACCOUNTS_HEADER = "account_id,hospital_name,city,state\n"
_CLAIMS_HEADER = (
    "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
    "expected_amount,denial_date,denial_received_date,denial_reason,status,"
    "next_follow_up,created_at\n"
)
_PAYMENTS_HEADER = "account_id,claim_number,payment_date,amount,reference\n"


def _seed_ledger(
    db,
    *,
    claims: list[tuple[str, str]],
    payments: list[tuple[str, str, str, str]],
) -> None:
    """Import one hospital, its claims (claim_number, expected_amount), and remittance rows."""
    accounts_csv = _ACCOUNTS_HEADER + "H10,Edge Case General,Plano,TX\n"
    claim_rows = [_CLAIMS_HEADER]
    for claim_number, expected_amount in claims:
        claim_rows.append(
            f"H10,{claim_number},PT-{claim_number},Pioneer Mutual Health,2026-08-01,"
            f"50000.00,{expected_amount},2026-09-01,2026-09-15,Medical necessity,Appealed,,"
            "2026-10-01T10:00\n"
        )
    payment_rows = [_PAYMENTS_HEADER]
    for claim_number, payment_date, amount, reference in payments:
        payment_rows.append(f"H10,{claim_number},{payment_date},{amount},{reference}\n")

    import_csv_inputs(
        db,
        [
            CsvInput("accounts", "accounts.csv", accounts_csv.encode("utf-8")),
            CsvInput("claims", "claims.csv", "".join(claim_rows).encode("utf-8")),
            CsvInput("payments", "payments.csv", "".join(payment_rows).encode("utf-8")),
        ],
        source="cli",
    )


def test_month_boundary_last_day_and_first_day_land_in_correct_buckets(
    auth_client, app_instance, db
):
    _seed_ledger(
        db,
        claims=[("CLM-100", "10000.00")],
        payments=[
            ("CLM-100", "2026-10-31", "1111.11", "PMT-OCT-END"),
            ("CLM-100", "2026-11-01", "2222.22", "PMT-NOV-START"),
        ],
    )

    app_instance.dependency_overrides[get_today] = lambda: date(2026, 11, 15)

    oct_resp = auth_client.get("/api/dashboard/recovery?month=2026-10")
    assert oct_resp.status_code == 200
    oct_data = oct_resp.json()
    assert oct_data["month"] == "2026-10"
    assert oct_data["total_matched_recovered_cents"] == 111111
    assert oct_data["this_month_recovered_cents"] == 111111
    assert oct_data["total_matched_payment_count"] == 1
    assert sum(b["amount_cents"] for b in oct_data["by_hospital"]) == 111111
    assert sum(b["amount_cents"] for b in oct_data["by_payer"]) == 111111

    nov_resp = auth_client.get("/api/dashboard/recovery?month=2026-11")
    assert nov_resp.status_code == 200
    nov_data = nov_resp.json()
    assert nov_data["month"] == "2026-11"
    assert nov_data["total_matched_recovered_cents"] == 222222
    assert nov_data["this_month_recovered_cents"] == 222222
    assert nov_data["total_matched_payment_count"] == 1
    assert sum(b["amount_cents"] for b in nov_data["by_hospital"]) == 222222
    assert sum(b["amount_cents"] for b in nov_data["by_payer"]) == 222222

    expected_series = [
        {"month": "2026-10", "amount_cents": 111111, "payment_count": 1},
        {"month": "2026-11", "amount_cents": 222222, "payment_count": 1},
    ]
    assert oct_data["recovery_over_time"] == expected_series
    assert nov_data["recovery_over_time"] == expected_series

    # All-months view tracks "this month" from the injected business clock.
    app_instance.dependency_overrides[get_today] = lambda: date(2026, 10, 31)
    all_on_oct31 = auth_client.get("/api/dashboard/recovery").json()
    assert all_on_oct31["total_matched_recovered_cents"] == 333333
    assert all_on_oct31["this_month_recovered_cents"] == 111111
    assert all_on_oct31["recovery_over_time"] == expected_series

    app_instance.dependency_overrides[get_today] = lambda: date(2026, 11, 1)
    all_on_nov1 = auth_client.get("/api/dashboard/recovery").json()
    assert all_on_nov1["total_matched_recovered_cents"] == 333333
    assert all_on_nov1["this_month_recovered_cents"] == 222222


def test_year_rollover_dec_31_and_jan_1(auth_client, app_instance, db):
    _seed_ledger(
        db,
        claims=[("CLM-200", "20000.00")],
        payments=[
            ("CLM-200", "2026-12-31", "3000.05", "PMT-2026-END"),
            ("CLM-200", "2027-01-01", "4500.10", "PMT-2027-START"),
        ],
    )

    app_instance.dependency_overrides[get_today] = lambda: date(2026, 12, 31)
    dec_data = auth_client.get("/api/dashboard/recovery?month=2026-12").json()
    assert dec_data["month"] == "2026-12"
    assert dec_data["total_matched_recovered_cents"] == 300005
    assert dec_data["this_month_recovered_cents"] == 300005
    assert dec_data["total_matched_payment_count"] == 1

    jan_data = auth_client.get("/api/dashboard/recovery?month=2027-01").json()
    assert jan_data["month"] == "2027-01"
    assert jan_data["total_matched_recovered_cents"] == 450010
    assert jan_data["this_month_recovered_cents"] == 450010
    assert jan_data["total_matched_payment_count"] == 1

    expected_series = [
        {"month": "2026-12", "amount_cents": 300005, "payment_count": 1},
        {"month": "2027-01", "amount_cents": 450010, "payment_count": 1},
    ]
    assert dec_data["recovery_over_time"] == expected_series
    assert jan_data["recovery_over_time"] == expected_series

    all_dec31 = auth_client.get("/api/dashboard/recovery").json()
    assert all_dec31["total_matched_recovered_cents"] == 750015
    assert all_dec31["this_month_recovered_cents"] == 300005

    app_instance.dependency_overrides[get_today] = lambda: date(2027, 1, 1)
    all_jan1 = auth_client.get("/api/dashboard/recovery").json()
    assert all_jan1["total_matched_recovered_cents"] == 750015
    assert all_jan1["this_month_recovered_cents"] == 450010


@pytest.mark.parametrize("bad_month", ["2026-13", "abcd", "2026-00", "2026-1", "2026/12"])
def test_invalid_month_returns_422(auth_client, bad_month):
    resp = auth_client.get(f"/api/dashboard/recovery?month={bad_month}")
    assert resp.status_code == 422


def test_held_payments_excluded_from_matched_recovered_totals(auth_client, app_instance, db):
    app_instance.dependency_overrides[get_today] = lambda: date(2026, 12, 15)

    _seed_ledger(
        db,
        claims=[("CLM-500", "10000.00")],
        payments=[
            ("CLM-500", "2026-12-10", "5000.00", "PMT-MATCHED-1"),
            # Negative reversal in the same month: held unmatched with NEGATIVE_PAYMENT.
            ("CLM-500", "2026-12-12", "-1250.00", "PMT-NEG-1"),
            # Negative reversal in an otherwise-empty month must not create a month bucket.
            ("CLM-500", "2026-11-30", "-500.00", "PMT-NEG-NOV"),
            # Zero amount: held unmatched with ZERO_PAYMENT.
            ("CLM-500", "2026-12-12", "0.00", "PMT-ZERO-1"),
            # Bad payment date: held unmatched with INVALID_PAYMENT_DATE.
            ("CLM-500", "not-a-date", "700.00", "PMT-BADDATE-1"),
            # Blank reference: held unmatched with MISSING_PAYMENT_REFERENCE.
            ("CLM-500", "2026-12-13", "400.00", ""),
            # Orphan remittance for nonexistent claim.
            ("NO-SUCH-CLAIM", "2026-12-14", "900.00", "PMT-ORPHAN-1"),
        ],
    )

    neg = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-NEG-1"))
    assert neg is not None
    assert neg.is_unmatched is True
    assert neg.claim_id is None
    assert neg.data_quality_flags == ["NEGATIVE_PAYMENT"]

    for url in ("/api/dashboard/recovery?month=2026-12", "/api/dashboard/recovery"):
        resp = auth_client.get(url)
        assert resp.status_code == 200
        data = resp.json()

        assert data["total_matched_recovered_cents"] == 500000
        assert data["this_month_recovered_cents"] == 500000
        assert data["total_matched_payment_count"] == 1
        assert sum(b["amount_cents"] for b in data["by_hospital"]) == 500000
        assert sum(b["payment_count"] for b in data["by_hospital"]) == 1
        assert sum(b["amount_cents"] for b in data["by_payer"]) == 500000
        assert sum(b["payment_count"] for b in data["by_payer"]) == 1
        assert data["recovery_over_time"] == [
            {"month": "2026-12", "amount_cents": 500000, "payment_count": 1}
        ]
        # Held negative payment must not reduce verified cash or inflate remaining owed.
        assert data["open_remaining_owed_cents"] == 500000

        quarantine = data["unmatched_quarantine"]
        assert quarantine["count"] == 6
        held_by_ref = {item["reference_normalized"]: item for item in quarantine["items"]}
        assert held_by_ref["PMT-NEG-1"]["amount_cents"] == -125000
        assert held_by_ref["PMT-NEG-NOV"]["amount_cents"] == -50000
        # Headline is the gross amount held; reversals add to it and are also split out.
        assert quarantine["total_amount_cents"] == 125000 + 50000 + 0 + 70000 + 40000 + 90000
        assert quarantine["held_reversal_count"] == 2
        assert quarantine["held_reversal_cents"] == 175000
        assert held_by_ref["PMT-NEG-1"]["data_quality_flags"] == ["NEGATIVE_PAYMENT"]
        assert held_by_ref["PMT-ZERO-1"]["data_quality_flags"] == ["ZERO_PAYMENT"]
        assert held_by_ref["PMT-BADDATE-1"]["data_quality_flags"] == ["INVALID_PAYMENT_DATE"]
        assert held_by_ref[""]["data_quality_flags"] == ["MISSING_PAYMENT_REFERENCE"]
        assert held_by_ref["PMT-ORPHAN-1"]["data_quality_flags"] == []
        assert set(held_by_ref) == {
            "PMT-NEG-1",
            "PMT-NEG-NOV",
            "PMT-ZERO-1",
            "PMT-BADDATE-1",
            "",
            "PMT-ORPHAN-1",
        }

    nov = auth_client.get("/api/dashboard/recovery?month=2026-11").json()
    assert nov["total_matched_recovered_cents"] == 0
    assert nov["this_month_recovered_cents"] == 0
    assert nov["total_matched_payment_count"] == 0


def test_held_reversal_never_lowers_quarantine_headline_or_ai_fallback(db):
    from app.services.ai_service import (
        _fallback_dashboard_narrative,
        advisory_conflicts_with_dashboard,
    )
    from app.services.dashboard import compute_recovery_dashboard

    _seed_ledger(
        db,
        claims=[("CLM-700", "10000.00")],
        payments=[("CLM-700", "2026-12-12", "-1250.00", "PMT-NEG-ONLY")],
    )
    dash = compute_recovery_dashboard(db, month=None, calendar_month="2026-12")
    quarantine = dash.unmatched_quarantine
    assert quarantine.count == 1
    assert quarantine.total_amount_cents == 125000
    assert quarantine.held_reversal_count == 1
    assert quarantine.held_reversal_cents == 125000
    assert quarantine.items[0].amount_cents == -125000

    narrative, highlights = _fallback_dashboard_narrative(dash)
    text = " ".join([narrative, *highlights])
    assert "$1,250.00" in text
    assert "$-" not in text
    assert not advisory_conflicts_with_dashboard([narrative, *highlights], dash)
