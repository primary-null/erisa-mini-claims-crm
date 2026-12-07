"""Tests for work queue sorting/filtering, claim details, status transitions, and activities."""

from datetime import date, datetime
import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.clock import get_today
from app.db.session import get_db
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

    # Exact expected Work Today order at FIXED_TEST_TODAY (2026-12-07), derived by hand from
    # data/claims.csv + data/payments.csv:
    #   Bucket 0: urgent 0..30d (days_until_deadline asc, remaining_owed_cents desc)
    #   Bucket 1: missing/sentinel denial_received_date (remaining_owed_cents desc)
    #   Bucket 2: standard >30d (days_until_deadline asc, remaining_owed_cents desc)
    #   Bucket 3: Appealed (remaining_owed_cents desc)
    expected_today_order = [
        # Bucket 0: urgent (0 <= days <= 30)
        ("H05", "5918666"),  # drd 2026-06-14 -> 4d, $1,840.00
        ("H02", "3292609"),  # drd 2026-06-20 -> 10d, $32,422.64
        # Bucket 1: missing / sentinel denial_received_date (NULL deadline), remaining desc
        ("H01", "4582760"),  # sentinel 1999-01-01, $42,382.61
        ("H03", "8074056"),  # sentinel 01/01/1900, $33,521.63
        ("H03", "9526367"),  # blank, $32,403.96
        # Bucket 2: standard (>30d), days asc then remaining desc
        ("H06", "1775358"),  # 2026-07-12
        ("H04", "8668152"),  # 2026-07-16
        ("H06", "3119377"),  # 2026-07-17
        ("H04", "7738390"),  # 2026-08-04
        ("H02", "3397841"),  # 2026-08-11
        ("H08", "1761249"),  # 2026-08-18
        ("H01", "1378824"),  # 2026-08-19
        ("H08", "8551281"),  # 2026-08-20
        ("H03", "4247881"),  # 2026-08-21
        ("H07", "5939077"),  # 2026-08-28
        ("H06", "4164891"),  # 2026-09-03
        ("H03", "6375514"),  # 2026-09-05
        ("H04", "7837256"),  # 2026-09-07
        ("H06", "5063965"),  # 2026-09-08 tie: $6,085.31
        ("H04", "9896783"),  # 2026-09-10 tie: $24,643.13
        ("H04", "4923755"),  # 2026-09-10 tie: $8,566.29
        ("H04", "9805287"),  # 2026-09-13
        ("H03", "9268948"),  # 2026-09-14 tie: $30,493.73 > $6,280.00
        ("H05", "3601158"),  # 2026-09-14 tie: $6,280.00 ($9,480.00 - $3,200.00 paid)
        ("H03", "4540133"),  # 2026-09-26 tie: $10,211.77 > $6,825.57 remaining
        ("H06", "6726174"),  # 2026-09-27 tie: $53,261.52 > $19,475.60
        ("H08", "8276243"),  # 2026-09-27 tie: $19,475.60
        ("H05", "4526941"),  # 2026-10-04
        ("H02", "9561460"),  # 2026-10-12
        ("H02", "6486899"),  # 2026-10-15
        ("H02", "7801254"),  # 2026-10-24
        ("H08", "6362939"),  # 2026-10-27
        ("H08", "4951947"),  # 2026-11-14
        ("H01", "8783911"),  # 2026-11-17
        ("H04", "8721248"),  # 2026-11-30
        # Bucket 3: Appealed. The appeal is filed, so the filing deadline is met;
        # remaining owed desc, after every claim whose deadline still matters.
        ("H01", "3768150"),  # $43,378.27
        ("H04", "5212785"),  # $29,696.13
        ("H05", "8507796"),  # $26,183.14
        ("H08", "2413339"),  # $25,892.17
        ("H07", "7279503"),  # $21,589.60
        ("H02", "7155522"),  # $21,012.90
        ("H05", "4325707"),  # $19,080.25
        ("H03", "8385165"),  # $13,762.62
        ("H02", "9857682"),  # $13,513.36
        ("H01", "6438975"),  # $12,563.56
        ("H02", "8629464"),  # $11,062.54
        ("H07", "3958292"),  # $9,821.49
        ("H02", "3298254"),  # $6,825.57
        ("H02", "1895285"),  # $5,688.13
        ("H01", "7837256"),  # $4,981.98
        ("H03", "9631249"),  # $4,661.88
        ("H03", "7224277"),  # $2,292.38
        ("H06", "4373741"),  # $1,539.93
        ("H01", "7657979"),  # $0.00
    ]
    assert [(it["account_id"], it["normalized_claim_number"]) for it in items] == expected_today_order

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


def test_status_change_without_version_cannot_overwrite_a_concurrent_close(
    auth_client, db, app_instance, db_session_factory
):
    """A second writer closing the claim mid-request must win, not be reopened silently."""
    import_directory(db, DATA_DIR, source="cli")
    claim = db.scalar(
        select(Claim).where(Claim.status == "In Review").order_by(Claim.id).limit(1)
    )
    assert claim is not None
    claim_id = claim.id
    SessionFactory, engine = db_session_factory

    class ClosedMidRequest(Session):
        fired = False

        def get(self, entity, ident, **kwargs):
            obj = super().get(entity, ident, **kwargs)
            if entity is Claim and not ClosedMidRequest.fired:
                ClosedMidRequest.fired = True
                with SessionFactory() as other:
                    rival = other.get(Claim, ident)
                    rival.status = "Denied - Final"
                    rival.version += 1
                    other.commit()
            return obj

    racing = sessionmaker(
        bind=engine, class_=ClosedMidRequest, autoflush=False, expire_on_commit=False
    )

    def racing_db():
        with racing() as session:
            yield session

    app_instance.dependency_overrides[get_db] = racing_db
    resp = auth_client.post(f"/api/claims/{claim_id}/status", json={"status": "Appealed"})
    assert ClosedMidRequest.fired
    assert resp.status_code == 409

    db.expire_all()
    stored = db.get(Claim, claim_id)
    assert stored.status == "Denied - Final"
    assert stored.version == 1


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
