"""Tests for work queue sorting/filtering, claim details, status transitions, and activities."""

from datetime import date, datetime
import json

from sqlalchemy import func, select

from app.core.clock import get_today
from app.core.phi import contains_phi
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.payer import Payer
from app.models.payment import Payment
from app.services.importer import import_directory, refresh_claim_cash_flags
from tests.conftest import DATA_DIR


def test_work_queue_401s_views_and_sorting(client, auth_client, db, app_instance):
    # Unauthenticated endpoints return 401
    assert client.get("/api/claims").status_code == 401
    assert client.get("/api/claims/1").status_code == 401
    assert client.post("/api/claims/1/status", json={"status": "Appealed"}).status_code == 401
    assert (
        client.post("/api/claims/1/activities", json={"type": "Note", "note": "hi"}).status_code
        == 401
    )
    assert client.patch("/api/activities/1", json={"note": "edit"}).status_code == 401

    import_directory(db, DATA_DIR, source="cli")

    # Test view=today
    resp = auth_client.get("/api/claims?view=today&page_size=200")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) > 0

    # Excludes Denied - Final, Paid (both verified and $0), and days < 0
    for item in items:
        assert item["status"] != "Denied - Final"
        assert item["status"] != "Paid"
        if item["days_until_deadline"] is not None:
            assert item["days_until_deadline"] >= 0

    # Verify exact bucket ordering:
    # 0: 0 <= days <= 30 (asc days, desc remaining_owed_cents)
    # 1: days is None (desc remaining_owed_cents)
    # 2: days > 30 (asc days, desc remaining_owed_cents)
    def sort_tuple(item: dict) -> tuple[int, int, int, int]:
        d = item["days_until_deadline"]
        if d is not None and 0 <= d <= 30:
            return (0, d, -item["remaining_owed_cents"], item["id"])
        if d is None:
            return (1, 0, -item["remaining_owed_cents"], item["id"])
        return (2, d, -item["remaining_owed_cents"], item["id"])

    assert items == sorted(items, key=sort_tuple)

    # Sentinel-date claims (NULL deadline) must appear in bucket 1, NOT bucket 0 or expired
    null_deadline_keys = {
        (it["account_id"], it["normalized_claim_number"])
        for it in items
        if it["days_until_deadline"] is None
    }
    assert ("H03", "8074056") in null_deadline_keys
    assert ("H01", "4582760") in null_deadline_keys
    assert ("H03", "9526367") in null_deadline_keys

    # Paid-with-$0 H08/3550469 must appear in exceptions, NOT today
    exc_resp = auth_client.get("/api/claims?view=exceptions&page_size=200")
    assert exc_resp.status_code == 200
    exc_keys = {
        (it["account_id"], it["normalized_claim_number"]): it["data_quality_flags"]
        for it in exc_resp.json()["items"]
    }
    assert "PAID_WITHOUT_PAYMENT" in exc_keys[("H08", "3550469")]
    assert "FULLY_PAID_STILL_OPEN" in exc_keys[("H01", "7657979")]
    assert "PAYMENT_ON_FINAL_DENIAL" in exc_keys[("H03", "4275786")]

    # view=expired at 2026-12-07 includes H06/4192503 (denial_received=2026-05-26 -> deadline 2026-11-22)
    exp_resp = auth_client.get("/api/claims?view=expired&page_size=200")
    assert exp_resp.status_code == 200
    exp_keys = {(it["account_id"], it["normalized_claim_number"]) for it in exp_resp.json()["items"]}
    assert ("H06", "4192503") in exp_keys
    for it in exp_resp.json()["items"]:
        assert it["days_until_deadline"] < 0

    # Injectable clock check: shifting today forward moves more claims into expired
    app_instance.dependency_overrides[get_today] = lambda: date(2027, 2, 1)
    exp_later = auth_client.get("/api/claims?view=expired&page_size=200")
    assert exp_later.json()["total"] > exp_resp.json()["total"]

    # view=closed has Denied - Final and verified Paid claims (not H08/3550469)
    closed_resp = auth_client.get("/api/claims?view=closed&page_size=200")
    closed_keys = {
        (it["account_id"], it["normalized_claim_number"]) for it in closed_resp.json()["items"]
    }
    assert ("H08", "3550469") not in closed_keys
    assert ("H03", "8148451") in closed_keys
    assert ("H07", "437517A") in closed_keys

    # Search filter q and has_flags filter
    q_resp = auth_client.get("/api/claims?view=exceptions&q=7657979&has_flags=true")
    assert q_resp.json()["total"] == 1
    assert q_resp.json()["items"][0]["account_id"] == "H01"

    paid_closed = db.scalar(
        select(Claim).where(Claim.account_id == "H03", Claim.normalized_claim_number == "8148451")
    )
    matched = int(
        db.scalar(
            select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(
                Payment.claim_id == paid_closed.id,
                Payment.is_unmatched.is_(False),
            )
        )
        or 0
    )
    paid_closed.expected_amount_cents = matched + 1
    refresh_claim_cash_flags(db, paid_closed)
    db.commit()
    today_keys = {
        (it["account_id"], it["normalized_claim_number"])
        for it in auth_client.get("/api/claims?view=today&page_size=200").json()["items"]
    }
    closed_after = {
        (it["account_id"], it["normalized_claim_number"])
        for it in auth_client.get("/api/claims?view=closed&page_size=200").json()["items"]
    }
    exc_after = {
        (it["account_id"], it["normalized_claim_number"]): it["data_quality_flags"]
        for it in auth_client.get("/api/claims?view=exceptions&page_size=200").json()["items"]
    }
    assert ("H03", "8148451") in today_keys
    assert ("H03", "8148451") not in closed_after
    assert "PAID_WITH_REMAINING_BALANCE" in exc_after[("H03", "8148451")]


def test_claim_detail_denied_final_reopen_and_activity_revisions(auth_client, db):
    import_directory(db, DATA_DIR, source="cli")

    final_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H07", Claim.normalized_claim_number == "437517A")
    )
    assert final_claim is not None

    # Reopening Denied - Final without reason fails with 422
    r_no_reason = auth_client.post(
        f"/api/claims/{final_claim.id}/status",
        json={"status": "Appealed"},
    )
    assert r_no_reason.status_code == 422

    r_blank_reason = auth_client.post(
        f"/api/claims/{final_claim.id}/status",
        json={"status": "Appealed", "reason": "   "},
    )
    assert r_blank_reason.status_code == 422

    # Reopening with non-empty reason succeeds and records history
    r_paid_zero = auth_client.post(
        f"/api/claims/{final_claim.id}/status",
        json={"status": "Paid", "reason": "Trying to close without cash"},
    )
    assert r_paid_zero.status_code == 422

    r_ok = auth_client.post(
        f"/api/claims/{final_claim.id}/status",
        json={"status": "Appealed", "reason": "New ERISA plan SPD exception discovered"},
    )
    assert r_ok.status_code == 200
    detail = r_ok.json()
    assert detail["status"] == "Appealed"
    assert detail["status_history"][0]["previous_status"] == "Denied - Final"
    assert detail["status_history"][0]["new_status"] == "Appealed"
    assert detail["status_history"][0]["reason"] == "New ERISA plan SPD exception discovered"
    assert detail["status_history"][0]["changed_by_name"] == "K. Nguyen"

    # Fetch via GET /api/claims/{id} and verify status_history display names
    r_get = auth_client.get(f"/api/claims/{final_claim.id}")
    assert r_get.status_code == 200
    fetched = r_get.json()
    assert fetched["status_history"][0]["changed_by_name"] == "K. Nguyen"
    import_rows = [row for row in fetched["status_history"] if row["source"] == "import"]
    assert len(import_rows) >= 1
    for row in import_rows:
        assert row["changed_by_name"] == "CSV Import"
        assert row["changed_by_user_id"] is None
        assert "User #" not in (row["changed_by_name"] or "")
    assert "User #" not in json.dumps(fetched)

    # Create activity: server stamps current_user even if extra author fields passed
    act_create = auth_client.post(
        f"/api/claims/{final_claim.id}/activities",
        json={
            "type": "Call",
            "note": "Called plan administrator for PT-40098 appeal packet confirmation.",
            "author": "Spoofed User",
            "user_id": 999,
        },
    )
    assert act_create.status_code == 201
    act_data = act_create.json()
    assert act_data["author_name"] == "K. Nguyen"
    assert act_data["revisions"] == []

    # Edit activity -> creates ActivityRevision
    act_patch = auth_client.patch(
        f"/api/activities/{act_data['id']}",
        json={
            "type": "Email",
            "note": "Emailed plan administrator with supplemental ERISA SPD exhibit.",
            "edit_reason": "Corrected outreach channel",
        },
    )
    assert act_patch.status_code == 200
    patched = act_patch.json()
    assert patched["type"] == "Email"
    assert len(patched["revisions"]) == 1
    rev = patched["revisions"][0]
    assert rev["previous_type"] == "Call"
    assert rev["new_type"] == "Email"
    assert rev["edit_reason"] == "Corrected outreach channel"

    # Verify zero PHI in audit_logs
    for log in db.scalars(select(AuditLog)).all():
        serialized = json.dumps(log.details or {})
        assert not contains_phi(serialized)
        assert "patient_ref" not in (log.details or {})
        assert "note" not in (log.details or {})

    injection_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7738390")
    )
    timeline = auth_client.get(f"/api/claims/{injection_claim.id}").json()
    activity_dates = [row["activity_date"] for row in timeline["activities"]]
    assert activity_dates == sorted(activity_dates)
    assert len(activity_dates) >= 2
    assert timeline["patient_ref"]


def test_queue_omits_patient_ref_and_serves_complete_summary(auth_client, db):
    import_directory(db, DATA_DIR, source="cli")
    for view in ("today", "exceptions", "expired", "closed"):
        body = auth_client.get(f"/api/claims?view={view}&page=1&page_size=25").json()
        assert "patient_ref" not in json.dumps(body["items"])
        for item in body["items"]:
            assert "patient_ref" not in item

    extra_payer = Payer(name="Expired-Only Trust", normalized_key="EXPIRED-ONLY TRUST", is_unknown=False)
    db.add(extra_payer)
    db.flush()
    for i in range(201):
        db.add(
            Claim(
                account_id="H01",
                raw_claim_number=f"BULK{i:04d}",
                normalized_claim_number=f"BULK{i:04d}",
                patient_ref=f"PT-BULK-{i}",
                payer_id=None,
                billed_amount_cents=10000,
                expected_amount_cents=8000,
                denial_reason="Bulk fixture",
                status="New",
                appeal_deadline=date(2026, 12, 20),
                source_created_at=datetime(2026, 12, 1, 0, 0, 0),
                data_quality_flags=[],
            )
        )
    db.add(
        Claim(
            account_id="H02",
            raw_claim_number="EXPIREDONLY1",
            normalized_claim_number="EXPIREDONLY1",
            patient_ref="PT-EXPIRED-ONLY",
            payer_id=extra_payer.id,
            billed_amount_cents=50000,
            expected_amount_cents=40000,
            denial_reason="Window closed",
            status="Appealed",
            appeal_deadline=date(2026, 11, 1),
            source_created_at=datetime(2026, 10, 1, 0, 0, 0),
            data_quality_flags=[],
        )
    )
    db.commit()

    page = auth_client.get("/api/claims?view=today&page=1&page_size=25").json()
    assert page["summary"]["view_counts"]["today"] >= 201
    assert page["total"] >= 201
    assert len(page["items"]) == 25
    payer_names = {p["name"] for p in page["payers"]}
    assert "Expired-Only Trust" in payer_names
    assert page["summary"]["open_balance_cents"] >= 201 * 8000

    detail = auth_client.get(f"/api/claims/{page['items'][0]['id']}").json()
    assert "patient_ref" in detail
    assert detail["patient_ref"]


def test_claim_status_optimistic_concurrency(auth_client, db):
    import_directory(db, DATA_DIR, source="cli")

    claim = db.scalar(
        select(Claim).where(Claim.status == "In Review").order_by(Claim.id).limit(1)
    )
    assert claim is not None
    claim_id = claim.id

    fresh = auth_client.get(f"/api/claims/{claim_id}")
    assert fresh.status_code == 200
    assert fresh.json()["version"] == 0
    v0 = fresh.json()["version"]

    queue = auth_client.get("/api/claims?view=today&page_size=200").json()
    assert all(isinstance(item["version"], int) for item in queue["items"])

    # Matching expected_version: status changes and version bumps by one.
    r_ok = auth_client.post(
        f"/api/claims/{claim_id}/status",
        json={"status": "Appealed", "expected_version": v0},
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "Appealed"
    assert r_ok.json()["version"] == v0 + 1
    history_len = len(r_ok.json()["status_history"])

    # Stale expected_version: 409, nothing changes.
    r_stale = auth_client.post(
        f"/api/claims/{claim_id}/status",
        json={"status": "New", "expected_version": v0},
    )
    assert r_stale.status_code == 409
    assert r_stale.json()["detail"] == "Claim was updated by someone else. Refresh and retry."
    after = auth_client.get(f"/api/claims/{claim_id}").json()
    assert after["status"] == "Appealed"
    assert after["version"] == v0 + 1
    assert len(after["status_history"]) == history_len

    # Same-status POST with current version is a no-op and does not bump version.
    r_same = auth_client.post(
        f"/api/claims/{claim_id}/status",
        json={"status": "Appealed", "expected_version": v0 + 1},
    )
    assert r_same.status_code == 200
    assert r_same.json()["version"] == v0 + 1
    assert len(r_same.json()["status_history"]) == history_len

    # Omitting expected_version keeps the legacy behavior.
    r_compat = auth_client.post(f"/api/claims/{claim_id}/status", json={"status": "New"})
    assert r_compat.status_code == 200
    assert r_compat.json()["status"] == "New"
    assert r_compat.json()["version"] == v0 + 2


def test_reopen_without_reason_is_422_even_with_matching_version(auth_client, db):
    import_directory(db, DATA_DIR, source="cli")

    final_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H07", Claim.normalized_claim_number == "437517A")
    )
    assert final_claim is not None
    current = auth_client.get(f"/api/claims/{final_claim.id}").json()
    assert current["status"] == "Denied - Final"

    r = auth_client.post(
        f"/api/claims/{final_claim.id}/status",
        json={"status": "Appealed", "reason": "  ", "expected_version": current["version"]},
    )
    assert r.status_code == 422

    # 422 also wins over a stale version.
    r_stale = auth_client.post(
        f"/api/claims/{final_claim.id}/status",
        json={"status": "Appealed", "expected_version": current["version"] + 5},
    )
    assert r_stale.status_code == 422

    unchanged = auth_client.get(f"/api/claims/{final_claim.id}").json()
    assert unchanged["status"] == "Denied - Final"
    assert unchanged["version"] == current["version"]
