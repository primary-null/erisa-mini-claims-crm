"""A corrected re-send updates the held row it corrects instead of adding a payment."""

from datetime import date

from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.importing import ImportIssue
from tests.test_payment_dismissal import (
    _attach,
    _codes,
    _dismiss,
    _import,
    _payments,
    _quarantine,
    _seed_claim,
    _verified_cents,
)


def test_attached_blank_reference_row_is_corrected_not_counted_twice(auth_client, db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,")
    (held,) = _payments(db)
    assert held.data_quality_flags == ["MISSING_PAYMENT_REFERENCE"]
    assert _attach(auth_client, held.id, claim_id, confirm_held=True).status_code == 200
    assert _verified_cents(db) == 1234

    week2 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    assert week2.summary["payments_corrected"] == 1
    assert week2.summary["payments_matched"] == 0
    assert week2.summary["payments_held"] == 0

    (corrected,) = _payments(db)
    assert corrected.id == held.id
    assert corrected.reference_normalized == "PMT-777"
    assert corrected.data_quality_flags == []
    assert corrected.claim_id == claim_id and corrected.is_unmatched is False
    assert corrected.source_key.startswith("PMT-777|")
    assert _verified_cents(db) == 1234
    assert "PAYMENT_CORRECTED_BY_RESEND" in _codes(db, week2)
    audit = db.scalars(
        select(AuditLog).where(AuditLog.action == "payment.corrected_by_resend")
    ).one()
    assert audit.entity_id == str(held.id)
    assert audit.details["cured_flag"] == "MISSING_PAYMENT_REFERENCE"
    assert audit.details["attached_claim_id"] == claim_id

    # The corrected row now owns the clean identity: the same file again is a duplicate.
    week3 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    assert week3.summary["payments_skipped_duplicate"] == 1
    assert len(_payments(db)) == 1
    assert _verified_cents(db) == 1234


def test_unattached_blank_reference_row_is_corrected_then_auto_matched(db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,")
    assert _verified_cents(db) == 0

    week2 = _import(db, "h01 ,100,11/20/2026,$12.34,pmt-777")
    assert week2.summary["payments_corrected"] == 1
    assert week2.summary["payments_reconciled"] == 1
    (payment,) = _payments(db)
    assert payment.reference_normalized == "PMT-777"
    assert payment.claim_id == claim_id and payment.is_unmatched is False
    assert _verified_cents(db) == 1234
    assert _quarantine(db).count == 0


def test_corrected_row_keeps_its_other_hold_flags(db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-20,-50.00,")
    week2 = _import(db, "H01,100,2026-11-20,-50.00,REV-1")
    assert week2.summary["payments_corrected"] == 1
    (payment,) = _payments(db)
    assert payment.data_quality_flags == ["NEGATIVE_PAYMENT"]
    assert payment.is_unmatched is True
    assert _verified_cents(db) == 0


def test_held_bad_date_row_is_corrected_not_duplicated(db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,not-a-date,12.34,PMT-888")
    (held,) = _payments(db)
    assert held.data_quality_flags == ["INVALID_PAYMENT_DATE"]

    week2 = _import(db, "H01,100,2026-11-21,12.34,PMT-888")
    assert week2.summary["payments_corrected"] == 1
    assert week2.summary["payments_conflicts"] == 0
    (payment,) = _payments(db)
    assert payment.id == held.id
    assert payment.payment_date == date(2026, 11, 21)
    assert payment.data_quality_flags == []
    assert payment.claim_id == claim_id
    assert _verified_cents(db) == 1234


def test_attached_bad_date_row_is_corrected_by_resend(auth_client, db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,??,12.34,PMT-888")
    (held,) = _payments(db)
    attached = _attach(auth_client, held.id, claim_id, payment_date="2026-11-19")
    assert attached.status_code == 200, attached.text
    assert _verified_cents(db) == 1234

    week2 = _import(db, "H01,100,2026-11-21,12.34,PMT-888")
    assert week2.summary["payments_corrected"] == 1
    assert week2.summary["payments_held"] == 0
    (payment,) = _payments(db)
    assert payment.payment_date == date(2026, 11, 21)
    assert payment.claim_id == claim_id and payment.is_unmatched is False
    assert _verified_cents(db) == 1234
    audit = db.scalars(
        select(AuditLog).where(AuditLog.action == "payment.corrected_by_resend")
    ).one()
    assert audit.details["previous_payment_date"] == "2026-11-19"
    assert audit.details["payment_date"] == "2026-11-21"

    # A second re-send of the clean row is now an identical duplicate.
    week3 = _import(db, "H01,100,2026-11-21,12.34,PMT-888")
    assert week3.summary["payments_skipped_duplicate"] == 1
    assert len(_payments(db)) == 1


def test_clean_row_with_a_different_amount_is_not_a_correction(db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,")
    week2 = _import(db, "H01,100,2026-11-20,12.35,PMT-777")
    assert week2.summary["payments_corrected"] == 0
    assert len(_payments(db)) == 2


def test_ambiguous_correction_is_held_for_an_analyst(auth_client, db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,", "H01,100,2026-11-20,12.34,")
    originals = _payments(db)
    assert len(originals) == 2

    week2 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    assert week2.summary["payments_corrected"] == 0
    assert week2.summary["payments_held"] == 1
    payments = _payments(db)
    assert len(payments) == 3
    new = payments[-1]
    assert new.data_quality_flags == ["AMBIGUOUS_PAYMENT_CORRECTION"]
    assert new.is_unmatched is True and new.claim_id is None
    assert [p.reference_normalized for p in payments[:2]] == ["", ""]
    issue = db.scalars(
        select(ImportIssue).where(
            ImportIssue.batch_id == week2.id, ImportIssue.code == "AMBIGUOUS_PAYMENT_CORRECTION"
        )
    ).one()
    assert f"#{originals[0].id}" in issue.message and f"#{originals[1].id}" in issue.message
    assert _verified_cents(db) == 0

    refused = _attach(auth_client, new.id, claim_id)
    assert refused.status_code == 422
    assert "corrected re-send" in refused.json()["detail"]
    assert _attach(auth_client, new.id, claim_id, confirm_held=True).status_code == 200


def test_filled_reference_already_used_elsewhere_is_held_as_conflict(db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-01,99.00,PMT-777")
    _import(db, "H01,100,2026-11-20,12.34,")
    week3 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    assert week3.summary["payments_corrected"] == 0
    assert week3.summary["payments_conflicts"] == 1
    payments = _payments(db)
    assert payments[1].reference_normalized == ""
    assert payments[2].data_quality_flags == ["PAYMENT_REFERENCE_CONFLICT"]


def test_rows_in_the_same_file_do_not_correct_each_other(db):
    _seed_claim(db)
    batch = _import(db, "H01,100,2026-11-20,12.34,", "H01,100,2026-11-20,12.34,PMT-777")
    assert batch.summary["payments_corrected"] == 0
    assert len(_payments(db)) == 2


def test_dismissed_blank_reference_row_is_not_a_correction_candidate(auth_client, db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,")
    (held,) = _payments(db)
    assert _dismiss(auth_client, held.id).status_code == 200
    week2 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    assert week2.summary["payments_corrected"] == 0
    assert len(_payments(db)) == 2
