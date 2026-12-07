"""Tests for recovery dashboard exact-cent reconciliation and quarantine."""

from sqlalchemy import select

from app.models.claim import Claim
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
    assert data["total_matched_payment_count"] == 13
    assert data["total_matched_recovered_cents"] == 10478269

    # Exact-cent reconciliation across all three breakdowns
    hospital_sum = sum(b["amount_cents"] for b in data["by_hospital"])
    payer_sum = sum(b["amount_cents"] for b in data["by_payer"])
    time_sum = sum(b["amount_cents"] for b in data["recovery_over_time"])
    assert hospital_sum == 10478269
    assert payer_sum == 10478269
    assert time_sum == 10478269

    # Monthly buckets match 2026-10 (570450 cents) and 2026-11 (9907819 cents)
    by_m = {b["month"]: b["amount_cents"] for b in data["recovery_over_time"]}
    assert by_m["2026-10"] == 570450
    assert by_m["2026-11"] == 9907819
    assert data["this_month_recovered_cents"] == 9907819

    # Month parameter switching
    oct_resp = auth_client.get("/api/dashboard/recovery?month=2026-10")
    assert oct_resp.status_code == 200
    assert oct_resp.json()["this_month_recovered_cents"] == 570450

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

    # Verify LEFT JOIN safety: even if a claim has payer_id=NULL in DB, payment is not dropped
    sample_paid_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H03", Claim.normalized_claim_number == "4985042")
    )
    sample_paid_claim.payer_id = None
    db.commit()

    null_payer_dash = auth_client.get("/api/dashboard/recovery?month=2026-11").json()
    assert sum(b["amount_cents"] for b in null_payer_dash["by_payer"]) == 10478269
    unknown_after = [b for b in null_payer_dash["by_payer"] if b["payer_name"] == "Unknown Payer"]
    assert len(unknown_after) == 1
    assert unknown_after[0]["amount_cents"] == 1192541 + 1114143

    # Invalid month returns 422
    assert auth_client.get("/api/dashboard/recovery?month=2026-13").status_code == 422
