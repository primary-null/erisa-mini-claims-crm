"""Tests for manual attach of quarantined (unmatched) payments."""

from datetime import date, datetime

import pytest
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


# -- held rows ---------------------------------------------------------------------


def _held(db, *, flags: list[str], amount_cents: int = 150000, reference: str = "PMT-HELD") -> int:
    payment = Payment(
        claim_id=None,
        account_id="H02",
        raw_claim_number="7837256",
        normalized_claim_number="7837256",
        payment_date=date(2026, 12, 7),
        amount_cents=amount_cents,
        reference_raw=reference,
        reference_normalized=reference,
        data_quality_flags=flags,
        is_unmatched=True,
    )
    db.add(payment)
    db.commit()
    return payment.id


def _attach(auth_client, payment_id: int, claim_id: int, **extra):
    return auth_client.post(
        f"/api/payments/{payment_id}/attach",
        json={"claim_id": claim_id, "reason": "Analyst reviewed remit", **extra},
    )


def _matched_total(auth_client) -> int:
    return auth_client.get("/api/dashboard/recovery").json()["total_matched_recovered_cents"]


def _attach_audits(db) -> list[AuditLog]:
    return db.scalars(select(AuditLog).where(AuditLog.action == "payment.manual_attach")).all()


def test_dashboard_lists_hold_flags_per_item(auth_client, db):
    _seed(db)
    _held(db, flags=["NEGATIVE_PAYMENT"], amount_cents=-125000, reference="PMT-NEG")
    items = {
        i["reference_normalized"]: i
        for i in auth_client.get("/api/dashboard/recovery").json()["unmatched_quarantine"]["items"]
    }
    assert items["PMT-NEG"]["data_quality_flags"] == ["NEGATIVE_PAYMENT"]
    assert items[REFERENCE]["data_quality_flags"] == []


@pytest.mark.parametrize(
    ("flag", "amount_cents", "reference"),
    [
        ("NEGATIVE_PAYMENT", -125000, "PMT-NEG"),
        ("ZERO_PAYMENT", 0, "PMT-ZERO"),
        ("MISSING_PAYMENT_REFERENCE", 40000, ""),
    ],
)
def test_held_row_needs_confirmation(auth_client, db, flag, amount_cents, reference):
    ids = _seed(db)
    pid = _held(db, flags=[flag], amount_cents=amount_cents, reference=reference)

    refused = _attach(auth_client, pid, ids["H01"])
    assert refused.status_code == 422
    assert "confirm_held" in refused.json()["detail"]
    db.expire_all()
    assert db.get(Payment, pid).is_unmatched is True
    assert _matched_total(auth_client) == 0
    assert _attach_audits(db) == []

    ok = _attach(auth_client, pid, ids["H01"], confirm_held=True)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["is_unmatched"] is False
    # The flag still describes the remittance and is kept.
    assert body["data_quality_flags"] == [flag]
    assert _matched_total(auth_client) == amount_cents

    audits = _attach_audits(db)
    assert len(audits) == 1
    details = audits[0].details
    assert details["hold_flags"] == [flag]
    assert details["acknowledged_flags"] == [flag]
    assert details["cleared_flags"] == []
    assert details["reason"] == "Analyst reviewed remit"


def test_invalid_date_row_requires_real_payment_date(auth_client, db):
    ids = _seed(db)
    pid = _held(db, flags=["INVALID_PAYMENT_DATE"], reference="PMT-BADDATE")

    refused = _attach(auth_client, pid, ids["H01"], confirm_held=True)
    assert refused.status_code == 422
    assert "payment_date" in refused.json()["detail"]
    db.expire_all()
    assert db.get(Payment, pid).is_unmatched is True

    ok = _attach(auth_client, pid, ids["H01"], payment_date="2026-11-20")
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["payment_date"] == "2026-11-20"
    assert body["data_quality_flags"] == []

    db.expire_all()
    stored = db.get(Payment, pid)
    assert stored.payment_date == date(2026, 11, 20)
    assert stored.data_quality_flags == []
    details = _attach_audits(db)[0].details
    assert details["cleared_flags"] == ["INVALID_PAYMENT_DATE"]
    assert details["placeholder_payment_date"] == "2026-12-07"
    assert details["payment_date"] == "2026-11-20"

    # Cash lands in the real month, not the import-day placeholder month.
    nov = auth_client.get("/api/dashboard/recovery?month=2026-11").json()
    assert nov["total_matched_recovered_cents"] == 150000


def test_invalid_date_and_negative_needs_both(auth_client, db):
    ids = _seed(db)
    pid = _held(
        db,
        flags=["INVALID_PAYMENT_DATE", "NEGATIVE_PAYMENT"],
        amount_cents=-5000,
        reference="PMT-BOTH",
    )
    assert _attach(auth_client, pid, ids["H01"], payment_date="2026-11-20").status_code == 422
    assert _attach(auth_client, pid, ids["H01"], confirm_held=True).status_code == 422
    ok = _attach(auth_client, pid, ids["H01"], confirm_held=True, payment_date="2026-11-20")
    assert ok.status_code == 200, ok.text
    assert ok.json()["data_quality_flags"] == ["NEGATIVE_PAYMENT"]


def test_payment_date_rejected_when_date_was_valid(auth_client, db):
    ids = _seed(db)
    resp = _attach(auth_client, ids["payment"], ids["H01"], payment_date="2026-11-20")
    assert resp.status_code == 422
    db.expire_all()
    assert db.get(Payment, ids["payment"]).payment_date == date(2026, 11, 15)


def test_reference_conflict_cannot_be_attached(auth_client, db):
    ids = _seed(db)
    pid = _held(db, flags=["PAYMENT_REFERENCE_CONFLICT"], reference=REFERENCE)
    resp = _attach(auth_client, pid, ids["H01"], confirm_held=True)
    assert resp.status_code == 409
    detail = resp.json()["detail"]
    assert "already imported with different details" in detail
    # The remedy offered must be one that works: re-importing never clears a conflict.
    assert "dismiss it as a confirmed duplicate" in detail
    assert "re-import" not in detail
    db.expire_all()
    assert db.get(Payment, pid).is_unmatched is True
    assert _attach_audits(db) == []


def test_unflagged_row_ignores_confirm_held(auth_client, db):
    ids = _seed(db)
    resp = _attach(auth_client, ids["payment"], ids["H01"], confirm_held=True)
    assert resp.status_code == 200, resp.text
    details = _attach_audits(db)[0].details
    assert details["hold_flags"] == [] and details["acknowledged_flags"] == []
