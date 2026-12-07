"""Tests for recovery dashboard exact-cent reconciliation and quarantine."""

from sqlalchemy import func, select

from app.models.claim import Claim
from app.models.payment import Payment
from app.services.importer import import_directory
from tests.conftest import DATA_DIR


def test_dashboard_recovery_exact_cents_and_unknown_payer(client, auth_client, db):
    assert client.get("/api/dashboard/recovery").status_code == 401

    import_directory(db, DATA_DIR, source="cli")

    # Query November 2026 (12 matched payments in 2026-11; 1 in 2026-10: PMT-242983 on 10/31/2026)
    resp = auth_client.get("/api/dashboard/recovery?month=2026-11")
    assert resp.status_code == 200
    data = resp.json()

    assert data["month"] == "2026-11"
    assert data["this_month_recovered_cents"] == 9907819
    assert data["total_matched_recovered_cents"] == 9907819
    assert data["total_matched_payment_count"] == 12

    hospital_sum = sum(b["amount_cents"] for b in data["by_hospital"])
    payer_sum = sum(b["amount_cents"] for b in data["by_payer"])
    time_sum = sum(b["amount_cents"] for b in data["recovery_over_time"])
    assert hospital_sum == 9907819
    assert payer_sum == 9907819
    assert time_sum == 10478269

    by_m = {b["month"]: b["amount_cents"] for b in data["recovery_over_time"]}
    assert by_m["2026-10"] == 570450
    assert by_m["2026-11"] == 9907819

    oct_resp = auth_client.get("/api/dashboard/recovery?month=2026-10")
    assert oct_resp.status_code == 200
    oct_data = oct_resp.json()
    assert oct_data["this_month_recovered_cents"] == 570450
    assert oct_data["total_matched_recovered_cents"] == 570450

    # Unknown Payer includes payments for H02/3298254 (455038) + H02/8629464 (737503) = 1192541
    unknown_buckets = [b for b in data["by_payer"] if b["payer_name"] == "Unknown Payer"]
    assert len(unknown_buckets) == 1
    assert unknown_buckets[0]["is_unknown"] is True
    assert unknown_buckets[0]["amount_cents"] == 1192541

    # Unmatched quarantine is separate and equals PMT-243142 ($1,500.00 = 150000 cents)
    quarantine = data["unmatched_quarantine"]
    assert quarantine["count"] == 1
    assert quarantine["total_amount_cents"] == 150000
    assert quarantine["items"][0]["reference_normalized"] == "PMT-243142"
    assert quarantine["items"][0]["data_quality_flags"] == []
    assert quarantine["held_reversal_count"] == 0
    assert quarantine["held_reversal_cents"] == 0

    # Verify LEFT JOIN safety: even if a claim has payer_id=NULL in DB, payment is not dropped
    sample_paid_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H03", Claim.normalized_claim_number == "4985042")
    )
    sample_paid_claim.payer_id = None
    db.commit()

    null_payer_dash = auth_client.get("/api/dashboard/recovery?month=2026-11").json()
    assert sum(b["amount_cents"] for b in null_payer_dash["by_payer"]) == 9907819
    unknown_after = [b for b in null_payer_dash["by_payer"] if b["payer_name"] == "Unknown Payer"]
    assert len(unknown_after) == 1

    # Invalid month returns 422
    assert auth_client.get("/api/dashboard/recovery?month=2026-13").status_code == 422

    all_resp = auth_client.get("/api/dashboard/recovery")
    assert all_resp.status_code == 200
    all_data = all_resp.json()
    assert all_data["month"] == "all"
    assert all_data["total_matched_recovered_cents"] == 10478269
    assert all_data["this_month_recovered_cents"] == 0


def _expected_open_remaining(db) -> tuple[int, dict[str, int]]:
    """Open-pipeline remaining owed: Denied-Final and fully-paid Closed stay out.

    Paid with leftover cash (or Paid with $0 matched) still counts.
    """
    paid = dict(
        db.execute(
            select(Payment.claim_id, func.sum(Payment.amount_cents))
            .where(Payment.is_unmatched.is_(False), Payment.claim_id.is_not(None))
            .group_by(Payment.claim_id)
        ).all()
    )
    total = 0
    by_account: dict[str, int] = {}
    for claim in db.scalars(select(Claim)).all():
        paid_cents = int(paid.get(claim.id, 0) or 0)
        remaining = max(0, claim.expected_amount_cents - paid_cents)
        if claim.status == "Denied - Final":
            continue
        if claim.status == "Paid" and paid_cents > 0 and remaining == 0:
            continue
        total += remaining
        by_account[claim.account_id] = by_account.get(claim.account_id, 0) + remaining
    return total, by_account


def test_dashboard_month_filter_and_open_pipeline_remaining(auth_client, db):
    import_directory(db, DATA_DIR, source="cli")

    expected_open, expected_by_account = _expected_open_remaining(db)
    assert expected_open > 0

    # Empty month and explicit "all" both mean all-time
    blank = auth_client.get("/api/dashboard/recovery?month=").json()
    explicit_all = auth_client.get("/api/dashboard/recovery?month=all").json()
    default = auth_client.get("/api/dashboard/recovery").json()
    for payload in (blank, explicit_all, default):
        assert payload["month"] == "all"
        assert payload["total_matched_recovered_cents"] == 10478269
        assert sum(b["amount_cents"] for b in payload["by_hospital"]) == 10478269
        assert sum(b["amount_cents"] for b in payload["by_payer"]) == 10478269
        # Fixed test clock is 2026-12-07; no December payments in sample data
        assert payload["this_month_recovered_cents"] == 0

    nov = auth_client.get("/api/dashboard/recovery?month=2026-11").json()
    oct_ = auth_client.get("/api/dashboard/recovery?month=2026-10").json()
    assert nov["this_month_recovered_cents"] == nov["total_matched_recovered_cents"] == 9907819
    assert oct_["this_month_recovered_cents"] == oct_["total_matched_recovered_cents"] == 570450
    assert sum(b["amount_cents"] for b in oct_["by_hospital"]) == 570450
    assert sum(b["amount_cents"] for b in oct_["by_payer"]) == 570450
    assert sum(b["payment_count"] for b in oct_["by_hospital"]) == oct_["total_matched_payment_count"]
    assert (
        nov["total_matched_payment_count"] + oct_["total_matched_payment_count"]
        == default["total_matched_payment_count"]
    )

    for payload in (default, nov, oct_):
        # recovery_over_time is never month-filtered
        assert payload["recovery_over_time"] == default["recovery_over_time"]
        # remaining_owed_cents is current open pipeline, not month-filtered
        assert payload["open_remaining_owed_cents"] == expected_open
        assert sum(b["remaining_owed_cents"] for b in payload["by_hospital"]) == expected_open
        assert sum(b["remaining_owed_cents"] for b in payload["by_payer"]) == expected_open
        hospital_remaining = {
            b["account_id"]: b["remaining_owed_cents"]
            for b in payload["by_hospital"]
            if b["remaining_owed_cents"]
        }
        assert hospital_remaining == {k: v for k, v in expected_by_account.items() if v}
        # Unmatched quarantine is identical regardless of month
        assert payload["unmatched_quarantine"]["total_amount_cents"] == 150000
        assert payload["unmatched_quarantine"]["count"] == 1

    # Hospitals with open balance but no October cash still appear with amount_cents == 0
    oct_hospitals = {b["account_id"]: b for b in oct_["by_hospital"]}
    assert {k for k, v in expected_by_account.items() if v} <= set(oct_hospitals)
    assert any(b["amount_cents"] == 0 and b["remaining_owed_cents"] > 0 for b in oct_["by_hospital"])

    # Closing a claim as Denied - Final removes its balance from the open pipeline
    open_claim = db.scalar(
        select(Claim)
        .where(Claim.status.notin_(("Paid", "Denied - Final")), Claim.expected_amount_cents > 0)
        .order_by(Claim.id)
    )
    open_claim.status = "Denied - Final"
    db.commit()
    expected_after, _ = _expected_open_remaining(db)
    assert expected_after < expected_open
    after = auth_client.get("/api/dashboard/recovery?month=2026-11").json()
    assert after["open_remaining_owed_cents"] == expected_after
    assert sum(b["remaining_owed_cents"] for b in after["by_payer"]) == expected_after
    # Recovered cash is unaffected by status changes
    assert after["total_matched_recovered_cents"] == 9907819

    assert auth_client.get("/api/dashboard/recovery?month=2026-1").status_code == 422
    assert auth_client.get("/api/dashboard/recovery?month=nov").status_code == 422


def test_dashboard_open_remaining_includes_paid_leftover(auth_client, db):
    import_directory(db, DATA_DIR, source="cli")
    paid_claim = db.scalar(select(Claim).where(Claim.status == "Paid").order_by(Claim.id))
    assert paid_claim is not None
    paid_claim.expected_amount_cents = paid_claim.expected_amount_cents + 50_000
    db.commit()

    expected_open, _ = _expected_open_remaining(db)
    payload = auth_client.get("/api/dashboard/recovery").json()
    assert payload["open_remaining_owed_cents"] == expected_open
    assert expected_open >= 50_000
