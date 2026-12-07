"""Analysts can dismiss a quarantined payment as a confirmed duplicate."""

from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.account import Account
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.importing import ImportBatch, ImportIssue
from app.models.payment import Payment
from app.services.dashboard import compute_recovery_dashboard
from app.services.importer import CsvInput, import_csv_inputs

HEADER = "account_id,claim_number,payment_date,amount,reference"


def _seed_claim(db, account_id: str = "H01", claim_number: str = "100") -> int:
    if db.get(Account, account_id) is None:
        db.add(Account(id=account_id, hospital_name=f"Hospital {account_id}", city="T", state="TX"))
    claim = Claim(
        account_id=account_id,
        raw_claim_number=claim_number,
        normalized_claim_number=claim_number,
        patient_ref="PT-CORR",
        payer_id=None,
        billed_amount_cents=500000,
        expected_amount_cents=400000,
        denial_reason="Fixture",
        status="In Review",
        appeal_deadline=date(2027, 1, 30),
        source_created_at=datetime(2026, 11, 1),
        data_quality_flags=[],
    )
    db.add(claim)
    db.commit()
    return claim.id


def _import(db, *rows: str) -> ImportBatch:
    content = "\n".join([HEADER, *rows]).encode("utf-8") + b"\n"
    return import_csv_inputs(
        db, [CsvInput(category="payments", filename="payments.csv", content=content)], source="cli"
    )


def _payments(db) -> list[Payment]:
    db.expire_all()
    return list(db.scalars(select(Payment).order_by(Payment.id)))


def _verified_cents(db) -> int:
    return compute_recovery_dashboard(db, month=None, calendar_month="2026-12").total_matched_recovered_cents


def _quarantine(db):
    return compute_recovery_dashboard(db, month=None, calendar_month="2026-12").unmatched_quarantine


def _codes(db, batch: ImportBatch) -> list[str]:
    return [i.code for i in db.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch.id))]


def _attach(auth_client, payment_id: int, claim_id: int, **extra):
    return auth_client.post(
        f"/api/payments/{payment_id}/attach",
        json={"claim_id": claim_id, "reason": "Analyst reviewed remit", **extra},
    )


def _dismiss(auth_client, payment_id: int, **body):
    return auth_client.post(
        f"/api/payments/{payment_id}/dismiss",
        json={"reason": "Same remit as the first payment", **body},
    )


def test_dismiss_conflict_row_removes_it_from_quarantine_and_cash(auth_client, db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-01,99.00,PMT-777")
    _import(db, "H01,100,2026-11-01,98.00,PMT-777")
    first, conflict = _payments(db)
    assert _quarantine(db).count == 1
    assert _quarantine(db).total_amount_cents == 9800
    verified = _verified_cents(db)

    resp = _dismiss(auth_client, conflict.id, duplicate_of_payment_id=first.id)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["dismissed_at"] is not None
    assert body["dismissal_reason"] == "Same remit as the first payment"
    assert body["duplicate_of_payment_id"] == first.id
    assert body["claim_id"] is None

    quarantine = _quarantine(db)
    assert quarantine.count == 0 and quarantine.total_amount_cents == 0
    assert quarantine.items == []
    assert _verified_cents(db) == verified
    api_dash = auth_client.get("/api/dashboard/recovery").json()["unmatched_quarantine"]
    assert api_dash["count"] == 0

    audit = db.scalars(
        select(AuditLog).where(AuditLog.action == "payment.dismiss_duplicate")
    ).one()
    assert audit.entity_id == str(conflict.id)
    assert audit.details["reason"] == "Same remit as the first payment"
    assert audit.details["duplicate_of_payment_id"] == first.id
    assert audit.details["hold_flags"] == ["PAYMENT_REFERENCE_CONFLICT"]

    # It cannot be attached or dismissed again, and an identical re-send stays skipped.
    claim_id = db.scalar(select(Claim.id))
    again = _attach(auth_client, conflict.id, claim_id, confirm_held=True)
    assert again.status_code == 422
    assert "dismissed" in again.json()["detail"]
    assert _dismiss(auth_client, conflict.id).status_code == 422
    resend = _import(db, "H01,100,2026-11-01,98.00,PMT-777")
    assert resend.summary["payments_skipped_duplicate"] == 1
    assert _quarantine(db).count == 0


def test_dismissed_orphan_is_never_auto_linked(auth_client, db):
    db.add(Account(id="H01", hospital_name="Hospital H01", city="T", state="TX"))
    db.commit()
    _import(db, "H01,200,2026-11-01,50.00,PMT-ORPHAN")
    (orphan,) = _payments(db)
    assert orphan.is_unmatched is True and orphan.data_quality_flags == []
    assert _dismiss(auth_client, orphan.id).status_code == 200

    _seed_claim(db, claim_number="200")
    batch = _import(db, "H01,200,2026-11-02,1.00,PMT-OTHER")
    assert batch.summary["payments_reconciled"] == 0
    db.expire_all()
    stored = db.get(Payment, orphan.id)
    assert stored.claim_id is None and stored.dismissed_at is not None
    assert _verified_cents(db) == 100


def test_dismiss_validation(client, auth_client, db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,PMT-1", "H01,999,2026-11-20,5.00,PMT-2")
    matched, orphan = _payments(db)
    assert matched.claim_id == claim_id

    assert client.post(
        f"/api/payments/{orphan.id}/dismiss", json={"reason": "dup"}
    ).status_code == 401
    assert _dismiss(auth_client, orphan.id, reason="   ").status_code == 422
    assert _dismiss(auth_client, 999999).status_code == 404
    matched_resp = _dismiss(auth_client, matched.id)
    assert matched_resp.status_code == 422
    assert matched_resp.json()["detail"] == "Payment is already matched."
    assert _dismiss(auth_client, orphan.id, duplicate_of_payment_id=orphan.id).status_code == 422
    assert _dismiss(auth_client, orphan.id, duplicate_of_payment_id=999999).status_code == 422
    db.expire_all()
    assert db.get(Payment, orphan.id).dismissed_at is None
    assert db.scalars(
        select(AuditLog).where(AuditLog.action == "payment.dismiss_duplicate")
    ).all() == []


def test_alembic_dismissal_migration_round_trips_and_guards_downgrade(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    backend_dir = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "c3e9a5f7b2d4")
    engine = create_engine(url)
    try:
        cols = {c["name"] for c in inspect(engine).get_columns("payments")}
        assert {
            "dismissed_at",
            "dismissed_by_user_id",
            "dismissal_reason",
            "duplicate_of_payment_id",
        } <= cols
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO payments (account_id, raw_claim_number, normalized_claim_number, "
                    "payment_date, amount_cents, reference_raw, reference_normalized, "
                    "source_key, data_quality_flags, is_unmatched, created_at, dismissed_at, "
                    "dismissal_reason) VALUES ('H01', '7', '7', '2026-11-01', 100, 'PMT-1', "
                    "'PMT-1', 'PMT-1|a', '[]', 1, '2026-11-01 00:00:00', "
                    "'2026-12-01 00:00:00', 'dup')"
                )
            )
        with pytest.raises(RuntimeError, match="dismissed"):
            command.downgrade(cfg, "b7d2e4f6a8c1")
        with engine.begin() as conn:
            conn.execute(text("UPDATE payments SET dismissed_at = NULL"))
        command.downgrade(cfg, "b7d2e4f6a8c1")
        cols = {c["name"] for c in inspect(engine).get_columns("payments")}
        assert "dismissed_at" not in cols
    finally:
        engine.dispose()


def test_dismiss_and_attach_cannot_both_win(db, db_session_factory):
    from app.services.payment_attach import (
        PaymentConcurrentlyChanged,
        attach_unmatched_payment,
        dismiss_payment_as_duplicate,
    )

    claim_id = _seed_claim(db)
    _import(db, "H01,999,2026-11-20,5.00,PMT-RACE")
    (orphan,) = _payments(db)
    assert orphan.is_unmatched is True  # loaded (and cached) in this session

    SessionFactory, _ = db_session_factory
    with SessionFactory() as other:
        dismiss_payment_as_duplicate(other, payment_id=orphan.id, reason="dup", user_id=None)

    # This session still sees the stale, undismissed row; the guarded write refuses it.
    with pytest.raises(PaymentConcurrentlyChanged):
        attach_unmatched_payment(
            db, payment_id=orphan.id, claim_id=claim_id, reason="race", user_id=None
        )
    db.expire_all()
    stored = db.get(Payment, orphan.id)
    assert stored.claim_id is None and stored.dismissed_at is not None
    assert _verified_cents(db) == 0


def test_conflict_hold_message_offers_a_remedy_that_works(db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-01,99.00,PMT-777")
    week2 = _import(db, "H01,100,2026-11-01,98.00,PMT-777")
    message = db.scalars(
        select(ImportIssue.message).where(
            ImportIssue.batch_id == week2.id, ImportIssue.code == "PAYMENT_REFERENCE_CONFLICT"
        )
    ).one()
    assert "dismiss it as a confirmed duplicate" in message
    assert "does not clear this hold" in message
