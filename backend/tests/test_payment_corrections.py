"""Corrected re-sends never count cash twice: a date fix updates the held row in place,
and a blank-reference match is held for an analyst."""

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


def test_blank_reference_resend_is_held_not_counted_twice(auth_client, db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,")
    (held,) = _payments(db)
    assert held.data_quality_flags == ["MISSING_PAYMENT_REFERENCE"]
    assert _attach(auth_client, held.id, claim_id, confirm_held=True).status_code == 200
    assert _verified_cents(db) == 1234

    # Same account, claim, amount, and date with a reference: maybe the corrected
    # re-send, maybe a separate remittance. Held for an analyst, never counted again.
    week2 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    assert week2.summary["payments_corrected"] == 0
    assert week2.summary["payments_held"] == 1
    original, new = _payments(db)
    assert original.id == held.id and original.reference_normalized == ""
    assert new.data_quality_flags == ["AMBIGUOUS_PAYMENT_CORRECTION"]
    assert new.is_unmatched is True and new.claim_id is None
    assert _verified_cents(db) == 1234
    issue = db.scalars(
        select(ImportIssue).where(
            ImportIssue.batch_id == week2.id, ImportIssue.code == "AMBIGUOUS_PAYMENT_CORRECTION"
        )
    ).one()
    assert f"#{held.id}" in issue.message

    # The analyst confirms it repeats the attached payment.
    assert _dismiss(auth_client, new.id).status_code == 200
    assert _verified_cents(db) == 1234
    assert _quarantine(db).count == 0

    # Replaying either version later changes nothing.
    week3 = _import(db, "H01,100,2026-11-20,12.34,PMT-777")
    week4 = _import(db, "H01,100,2026-11-20,12.34,")
    assert week3.summary["payments_skipped_duplicate"] == 1
    assert week4.summary["payments_skipped_duplicate"] == 1
    assert len(_payments(db)) == 2
    assert _verified_cents(db) == 1234


def test_separate_remittance_with_matching_fields_is_not_absorbed(auth_client, db):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,2026-11-20,12.34,")
    (held,) = _payments(db)
    assert _attach(auth_client, held.id, claim_id, confirm_held=True).status_code == 200

    week2 = _import(db, "H01,100,2026-11-20,12.34,PMT-999")
    assert week2.summary["payments_corrected"] == 0
    _, new = _payments(db)
    assert _quarantine(db).count == 1
    # The analyst knows it is a second, real payment and attaches it.
    assert _attach(auth_client, new.id, claim_id, confirm_held=True).status_code == 200
    assert _verified_cents(db) == 2468


def test_bad_date_correction_keeps_its_other_hold_flags(db):
    _seed_claim(db)
    _import(db, "H01,100,not-a-date,-50.00,REV-1")
    week2 = _import(db, "H01,100,2026-11-20,-50.00,REV-1")
    assert week2.summary["payments_corrected"] == 1
    (payment,) = _payments(db)
    assert payment.data_quality_flags == ["NEGATIVE_PAYMENT"]
    assert payment.payment_date == date(2026, 11, 20)
    assert payment.is_unmatched is True
    assert _verified_cents(db) == 0


def test_replaying_the_original_bad_date_row_after_a_correction_is_a_duplicate(
    auth_client, db
):
    claim_id = _seed_claim(db)
    _import(db, "H01,100,not-a-date,12.34,PMT-888")
    _import(db, "H01,100,2026-11-21,12.34,PMT-888")
    (payment,) = _payments(db)
    assert payment.claim_id == claim_id
    assert payment.superseded_source_key is not None
    assert _verified_cents(db) == 1234

    replay = _import(db, "H01,100,not-a-date,12.34,PMT-888")
    assert replay.summary["payments_skipped_duplicate"] == 1
    assert replay.summary["payments_held"] == 0
    assert len(_payments(db)) == 1
    assert _verified_cents(db) == 1234


def test_conflict_held_bad_date_row_is_never_auto_corrected(db):
    _seed_claim(db)
    _import(db, "H01,100,2026-11-01,50.00,PMT-555")
    _import(db, "H01,100,not-a-date,12.34,PMT-555")
    first, held = _payments(db)
    assert "PAYMENT_REFERENCE_CONFLICT" in held.data_quality_flags

    week3 = _import(db, "H01,100,2026-11-21,12.34,PMT-555")
    assert week3.summary["payments_corrected"] == 0
    assert week3.summary["payments_conflicts"] == 1
    assert len(_payments(db)) == 3
    assert _verified_cents(db) == 5000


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
    # One flag, one set of instructions that work: a conflict row cannot be attached.
    assert payments[2].data_quality_flags == ["PAYMENT_REFERENCE_CONFLICT"]
    issue = db.scalars(
        select(ImportIssue).where(
            ImportIssue.batch_id == week3.id, ImportIssue.code == "PAYMENT_REFERENCE_CONFLICT"
        )
    ).one()
    assert f"#{payments[1].id}" in issue.message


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


def test_superseded_key_migration_backfills_and_keeps_dismissal_links(tmp_path):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    backend_dir = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "c3e9a5f7b2d4")

    insert = (
        "INSERT INTO payments (id, account_id, raw_claim_number, normalized_claim_number, "
        "payment_date, amount_cents, reference_raw, reference_normalized, source_key, "
        "data_quality_flags, is_unmatched, created_at, dismissed_at, dismissal_reason, "
        "duplicate_of_payment_id) VALUES (:id, 'H01', '7', '7', '2026-11-01', 1234, :ref, :ref, "
        ":key, '[]', :unmatched, '2026-11-01 00:00:00', :dismissed, :reason, :dup)"
    )
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text("PRAGMA foreign_keys=ON"))
            # Payment 1 was corrected by a re-send under the earlier importer.
            conn.execute(text(insert), {
                "id": 1, "ref": "PMT-1", "key": "PMT-1|new", "unmatched": 0,
                "dismissed": None, "reason": None, "dup": None,
            })
            # Payment 2 was dismissed as a duplicate of payment 1.
            conn.execute(text(insert), {
                "id": 2, "ref": "PMT-1", "key": "PMT-1|other", "unmatched": 1,
                "dismissed": "2026-12-01 00:00:00", "reason": "dup", "dup": 1,
            })
            conn.execute(
                text(
                    "INSERT INTO audit_logs (action, entity_type, entity_id, details, created_at) "
                    "VALUES ('payment.corrected_by_resend', 'payment', '1', :details, "
                    "'2026-12-01 00:00:00')"
                ),
                {"details": '{"previous_source_key": "NOREF|abc|0"}'},
            )

        command.upgrade(cfg, "e5f1b8c3a9d2")
        with engine.connect() as conn:
            rows = dict(conn.execute(
                text("SELECT id, superseded_source_key FROM payments ORDER BY id")
            ).all())
            assert rows == {1: "NOREF|abc|0", 2: None}
            assert conn.execute(
                text("SELECT duplicate_of_payment_id FROM payments WHERE id = 2")
            ).scalar() == 1

        command.downgrade(cfg, "c3e9a5f7b2d4")
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT duplicate_of_payment_id FROM payments WHERE id = 2")
            ).scalar() == 1
    finally:
        engine.dispose()
