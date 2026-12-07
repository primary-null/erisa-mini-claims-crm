"""Tests for manual attach of quarantined (unmatched) payments."""

from datetime import date, datetime

from sqlalchemy import select

from app.models.account import Account
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.payment import Payment

REFERENCE = "PMT-ATTACH-TEST-1"


def _seed(db) -> dict[str, int]:
    for acct in ("H01", "H02", "H04"):
        if db.get(Account, acct) is None:
            db.add(Account(id=acct, hospital_name=f"Hospital {acct}", city="Town", state="TX"))
    db.flush()
    claim_ids: dict[str, int] = {}
    for acct in ("H01", "H04"):
        claim = Claim(
            account_id=acct,
            raw_claim_number="7837256",
            normalized_claim_number="7837256",
            patient_ref=f"PT-ATTACH-{acct}",
            payer_id=None,
            billed_amount_cents=300000,
            expected_amount_cents=200000,
            denial_reason="Attach fixture",
            status="In Review",
            appeal_deadline=date(2026, 12, 30),
            source_created_at=datetime(2026, 11, 1, 0, 0, 0),
            data_quality_flags=[],
        )
        db.add(claim)
        db.flush()
        claim_ids[acct] = claim.id
    payment = Payment(
        claim_id=None,
        account_id="H02",
        raw_claim_number="7837256",
        normalized_claim_number="7837256",
        payment_date=date(2026, 11, 15),
        amount_cents=150000,
        reference_raw=REFERENCE,
        reference_normalized=REFERENCE,
        is_unmatched=True,
    )
    db.add(payment)
    db.commit()
    claim_ids["payment"] = payment.id
    return claim_ids


def test_attach_requires_auth(client, db):
    ids = _seed(db)
    resp = client.post(
        f"/api/payments/{ids['payment']}/attach",
        json={"claim_id": ids["H01"], "reason": "Remit keyed to wrong hospital"},
    )
    assert resp.status_code == 401


def test_attach_unmatched_payment_across_accounts(auth_client, db):
    ids = _seed(db)

    before = auth_client.get("/api/dashboard/recovery").json()
    assert before["unmatched_quarantine"]["count"] == 1
    assert before["total_matched_recovered_cents"] == 0

    resp = auth_client.post(
        f"/api/payments/{ids['payment']}/attach",
        json={"claim_id": ids["H01"], "reason": "Remit keyed to wrong hospital"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"] == ids["payment"]
    assert body["claim_id"] == ids["H01"]
    assert body["is_unmatched"] is False
    # Remittance fields stay as imported.
    assert body["account_id"] == "H02"
    assert body["normalized_claim_number"] == "7837256"
    assert body["reference_normalized"] == REFERENCE
    assert body["amount_cents"] == 150000

    db.expire_all()
    stored = db.get(Payment, ids["payment"])
    assert stored.claim_id == ids["H01"]
    assert stored.account_id == "H02"
    assert stored.is_unmatched is False

    # Only the chosen claim received the payment.
    h04_payments = db.scalars(select(Payment).where(Payment.claim_id == ids["H04"])).all()
    assert h04_payments == []

    audit = db.scalars(select(AuditLog).where(AuditLog.action == "payment.manual_attach")).all()
    assert len(audit) == 1
    assert audit[0].entity_type == "payment"
    assert audit[0].entity_id == str(ids["payment"])
    assert audit[0].details["target_account_id"] == "H01"
    assert audit[0].details["account_id"] == "H02"

    after = auth_client.get("/api/dashboard/recovery").json()
    refs = [i["reference_normalized"] for i in after["unmatched_quarantine"]["items"]]
    assert REFERENCE not in refs
    assert after["unmatched_quarantine"]["count"] == 0
    assert after["total_matched_recovered_cents"] == 150000
    assert after["total_matched_payment_count"] == 1

    # Second attach is rejected.
    again = auth_client.post(
        f"/api/payments/{ids['payment']}/attach",
        json={"claim_id": ids["H04"], "reason": "Try again"},
    )
    assert again.status_code == 422
    assert again.json()["detail"] == "Payment is already matched."


def test_attach_rejects_empty_reason(auth_client, db):
    ids = _seed(db)
    for reason in ("", "   "):
        resp = auth_client.post(
            f"/api/payments/{ids['payment']}/attach",
            json={"claim_id": ids["H01"], "reason": reason},
        )
        assert resp.status_code == 422
    db.expire_all()
    assert db.get(Payment, ids["payment"]).is_unmatched is True


def test_attach_not_found(auth_client, db):
    ids = _seed(db)
    missing_payment = auth_client.post(
        "/api/payments/999999/attach",
        json={"claim_id": ids["H01"], "reason": "Remit keyed to wrong hospital"},
    )
    assert missing_payment.status_code == 404

    missing_claim = auth_client.post(
        f"/api/payments/{ids['payment']}/attach",
        json={"claim_id": 999999, "reason": "Remit keyed to wrong hospital"},
    )
    assert missing_claim.status_code == 404
