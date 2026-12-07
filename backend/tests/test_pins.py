"""Claim pins use isolated, synthetic claims."""

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core.clock import utc_now
from app.models.account import Account
from app.models.audit import AuditLog
from app.models.claim import Claim
from tests.conftest import FIXED_TEST_TODAY


@pytest.fixture()
def make_claims(db):
    db.add(Account(id="PIN", hospital_name="Test Hospital", city="Test City", state="TX"))
    db.commit()

    def create(count):
        claims = [
            Claim(
                account_id="PIN",
                raw_claim_number=f"PIN-{i}",
                normalized_claim_number=f"PIN-{i}",
                patient_ref="TEST",
                billed_amount_cents=200,
                expected_amount_cents=100,
                appeal_deadline=FIXED_TEST_TODAY + timedelta(days=i),
                denial_reason="Test denial",
                status="In Review",
                source_created_at=utc_now(),
            )
            for i in range(count)
        ]
        db.add_all(claims)
        db.commit()
        return [claim.id for claim in claims]

    return create


def test_pin_requires_authentication(client, make_claims):
    claim_id, = make_claims(1)
    assert client.post(f"/api/claims/{claim_id}/pin").status_code == 401


def test_pin_and_unpin_are_idempotent(auth_client, db, make_claims):
    claim_id, = make_claims(1)
    detail_url = f"/api/claims/{claim_id}"
    pin_url = f"{detail_url}/pin"
    assert auth_client.get(detail_url).json()["pinned"] is False

    for response in (auth_client.post(pin_url, json={}), auth_client.post(pin_url)):
        assert response.status_code == 200
        assert response.json() == {"pinned": True, "claim_id": claim_id}
    assert auth_client.get(detail_url).json()["pinned"] is True

    for _ in range(2):
        response = auth_client.delete(pin_url)
        assert response.status_code == 200
        assert response.json() == {"pinned": False, "claim_id": claim_id}
        assert auth_client.get(detail_url).json()["pinned"] is False

    entries = db.scalars(
        select(AuditLog).where(AuditLog.action.in_(("claim.pin", "claim.unpin"))).order_by(AuditLog.id)
    ).all()
    assert [(row.action, row.entity_type, row.entity_id, row.details) for row in entries] == [
        ("claim.pin", "claim", str(claim_id), {"claim_id": claim_id}),
        ("claim.unpin", "claim", str(claim_id), {"claim_id": claim_id}),
    ]


def test_missing_claim_returns_404(auth_client):
    assert auth_client.post("/api/claims/999/pin").status_code == 404
    assert auth_client.delete("/api/claims/999/pin").status_code == 404


def test_pins_are_private(auth_client, client, make_claims):
    claim_id, = make_claims(1)
    url = f"/api/claims/{claim_id}"
    assert auth_client.post(f"{url}/pin").status_code == 200
    login = client.post(
        "/api/auth/login",
        json={"email": "m.chen@erisarecovery.com", "password": "AnalystDemo!1"},
    )
    assert login.status_code == 200
    assert client.get(url).json()["pinned"] is False
    assert client.get("/api/claims?view=today").json()["items"][0]["pinned"] is False
    assert client.get("/api/claims?view=today&pinned=true").json()["items"] == []
    assert client.delete(f"{url}/pin").status_code == 200
    assert auth_client.get(url).json()["pinned"] is True


def test_pins_filter_without_overriding_deadline_order(auth_client, make_claims, db):
    urgent, pinned, second_pin, closed = make_claims(4)
    db.get(Claim, pinned).appeal_deadline = FIXED_TEST_TODAY + timedelta(days=60)
    db.get(Claim, second_pin).appeal_deadline = FIXED_TEST_TODAY + timedelta(days=60)
    db.get(Claim, pinned).expected_amount_cents = 50
    db.get(Claim, closed).status = "Denied - Final"
    db.commit()
    queue_url = "/api/claims?view=today"
    assert [item["id"] for item in auth_client.get(queue_url).json()["items"]] == [
        urgent, second_pin, pinned
    ]
    for claim_id in (second_pin, pinned, closed):
        assert auth_client.post(f"/api/claims/{claim_id}/pin").status_code == 200

    today = auth_client.get(queue_url).json()
    items = today["items"]
    assert today["pinned_count"] == 3
    assert [(item["id"], item["pinned"]) for item in items] == [
        (urgent, False), (second_pin, True), (pinned, True)
    ]
    assert [item["days_until_deadline"] for item in items] == [0, 60, 60]
    filtered = auth_client.get(f"{queue_url}&pinned=true").json()
    assert filtered["total"] == 2
    assert filtered["pinned_count"] == 3
    assert [item["id"] for item in filtered["items"]] == [second_pin, pinned]
    searched = auth_client.get(f"{queue_url}&pinned=true&q=PIN-1").json()
    assert [item["id"] for item in searched["items"]] == [pinned]
    closed_view = auth_client.get("/api/claims?view=closed").json()
    assert closed_view["pinned_count"] == 3
    assert [item["id"] for item in closed_view["items"]] == [closed]


def test_pin_limit(auth_client, make_claims):
    claim_ids = make_claims(51)
    for claim_id in claim_ids[:50]:
        assert auth_client.post(f"/api/claims/{claim_id}/pin").status_code == 200

    assert auth_client.post(f"/api/claims/{claim_ids[0]}/pin").status_code == 200
    response = auth_client.post(f"/api/claims/{claim_ids[-1]}/pin")
    assert response.status_code == 422
    assert response.json() == {"detail": "Pin limit is 50 claims."}
    assert auth_client.delete(f"/api/claims/{claim_ids[0]}/pin").status_code == 200
    assert auth_client.post(f"/api/claims/{claim_ids[-1]}/pin").status_code == 200
