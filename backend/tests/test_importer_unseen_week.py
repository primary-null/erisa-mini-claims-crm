"""Unseen weekly batch: dirty rows the sample data never shows.

Week 1 is the sample `data/` export. Week 2 is `tests/fixtures/unseen_week/`, which
exercises every case the importer has to survive on data it has never seen. Each test
asserts the outcome of specific rows.
"""

from datetime import date, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.models.account import Account
from app.models.activity import Activity
from app.models.claim import Claim
from app.models.importing import ImportBatch, ImportIssue
from app.models.payer import Payer
from app.models.payment import Payment
from app.services.dashboard import compute_recovery_dashboard
from app.services.importer import (
    CsvInput,
    ImportValidationError,
    import_csv_inputs,
    import_directory,
)
from app.services.normalization import (
    canonical_activity_type,
    canonical_claim_status,
    normalize_account_id,
    normalize_claim_number,
    normalize_payer,
    parse_currency_cents,
    parse_date_flexible,
)
from app.services.work_queue import get_claim_detail
from tests.conftest import DATA_DIR, FIXED_TEST_TODAY

UNSEEN_DIR = Path(__file__).resolve().parent / "fixtures" / "unseen_week"

SAMPLE_MATCHED_CENTS = 10478269
SAMPLE_NOV_CENTS = 9907819
NEW_MATCHED_CENTS = 450000 + 100000 + 70000 + 80000 + 10000 + 1000


def _claim(db, account_id: str, claim_number: str) -> Claim | None:
    return db.scalar(
        select(Claim).where(
            Claim.account_id == account_id, Claim.normalized_claim_number == claim_number
        )
    )


def _payment(db, reference: str) -> list[Payment]:
    return list(
        db.scalars(
            select(Payment).where(Payment.reference_normalized == reference).order_by(Payment.id)
        )
    )


def _issues(db, batch: ImportBatch) -> list[ImportIssue]:
    return list(db.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch.id)))


def _codes_for(db, batch: ImportBatch, entity_key: str) -> set[str]:
    return {i.code for i in _issues(db, batch) if i.entity_key == entity_key}


@pytest.fixture()
def two_weeks(db):
    week1 = import_directory(db, DATA_DIR, source="cli")
    week2 = import_directory(db, UNSEEN_DIR, source="cli")
    return week1, week2


# --- Normalization unit checks -------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("in review", "In Review"),
        ("APPEALED", "Appealed"),
        ("Denied - final", "Denied - Final"),
        ("Denied – Final", "Denied - Final"),
        ("Denied—Final", "Denied - Final"),
        (" denied-final ", "Denied - Final"),
        ("in_review", "In Review"),
        ("Pending Review", None),
        ("Denied", None),
        ("", None),
    ],
)
def test_claim_status_is_case_space_and_dash_insensitive(raw, expected):
    assert canonical_claim_status(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("call", "Call"),
        (" EMAIL ", "Email"),
        ("Phone", "Call"),
        ("phone call", "Call"),
        ("e-mail", "Email"),
        ("chat", "Chat"),
        ("Fax", None),
    ],
)
def test_activity_type_normalization_and_documented_synonyms(raw, expected):
    assert canonical_activity_type(raw) == expected


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("$27,118.42", 2711842),
        ("($1,000.00)", -100000),
        ("-$50.00", -5000),
        ("$-50", -5000),
        ("50.00-", -5000),
        ("USD 1,500", 150000),
        (" 0.00 ", 0),
    ],
)
def test_currency_parsing_accepts_accounting_formats(raw, cents):
    assert parse_currency_cents(raw) == cents


@pytest.mark.parametrize("raw", ["abc", "Infinity", "NaN", "1e3", "", "$", "1.2.3"])
def test_currency_parsing_rejects_garbage(raw):
    with pytest.raises(ValueError):
        parse_currency_cents(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-12-02", date(2026, 12, 2)),
        ("12/02/2026", date(2026, 12, 2)),
        ("12/2/26", date(2026, 12, 2)),
        ("Dec 2, 2026", date(2026, 12, 2)),
        ("December 2 2026", date(2026, 12, 2)),
        ("02-Dec-2026", date(2026, 12, 2)),
        ("2026-12-02T14:30:00", date(2026, 12, 2)),
        ("2026-12-02 14:30", date(2026, 12, 2)),
        ("2026-12-02T00:00:00Z", date(2026, 12, 2)),
    ],
)
def test_date_parsing_accepts_common_export_formats(raw, expected):
    assert parse_date_flexible(raw) == expected


@pytest.mark.parametrize("raw", ["2026-02-30", "TBD", "13/45/2026", "soon"])
def test_date_parsing_rejects_impossible_or_garbage_dates(raw):
    with pytest.raises(ValueError):
        parse_date_flexible(raw)


def test_identity_normalization():
    assert normalize_claim_number("1007.0") == normalize_claim_number("1007") == "1007"
    assert normalize_claim_number(" 0001007 ") == "1007"
    assert normalize_claim_number("437517a") == "437517A"
    assert normalize_account_id(" h09 ") == "H09"
    assert normalize_payer("  pioneer MUTUAL health ")[1] == "PIONEER MUTUAL HEALTH"
    assert normalize_payer("BLUE CROSS OF TEXAS")[0] == "Blue Cross of Texas"


# --- Unseen weekly batch: per-row outcomes ---------------------------------------------


def test_accounts_are_case_normalized_and_blank_ids_do_not_abort(db, two_weeks):
    _, week2 = two_weeks
    h09 = db.get(Account, "H09")
    assert h09 is not None
    assert h09.hospital_name == "Lakeside Rehab Hospital"
    assert db.get(Account, "h09") is None
    assert week2.status == "completed"
    assert "BLANK_ACCOUNT_ID" in {i.code for i in _issues(db, week2)}
    # Every H09 claim row (including the ` h09` spelled one) landed on the account.
    assert db.scalar(select(func.count(Claim.id)).where(Claim.account_id == "H09")) == 10


def test_enum_variants_are_normalized_not_dropped(db, two_weeks):
    _, week2 = two_weeks
    assert _claim(db, "H09", "1001").status == "In Review"
    assert _claim(db, "H09", "1002").status == "Appealed"
    assert _claim(db, "H09", "1003").status == "Denied - Final"
    assert _claim(db, "H09", "1004").status == "Denied - Final"
    assert "INVALID_CLAIM_STATUS" not in {i.code for i in _issues(db, week2) if i.entity_key != "H09/1005"}


def test_unknown_status_keeps_claim_as_new_with_flag(db, two_weeks):
    _, week2 = two_weeks
    claim = _claim(db, "H09", "1005")
    assert claim is not None
    assert claim.status == "New"
    assert "INVALID_CLAIM_STATUS" in claim.data_quality_flags
    assert "INVALID_CLAIM_STATUS" in _codes_for(db, week2, "H09/1005")


def test_bad_non_key_cells_become_null_plus_flag(db, two_weeks):
    follow_up = _claim(db, "H09", "1006")
    assert follow_up.next_follow_up is None
    assert "INVALID_NEXT_FOLLOW_UP" in follow_up.data_quality_flags

    impossible_dos = _claim(db, "H09", "1007")
    assert impossible_dos is not None, "1007.0 must normalize to 1007"
    assert impossible_dos.raw_claim_number == "1007.0"
    assert impossible_dos.date_of_service is None
    assert "INVALID_DATE_OF_SERVICE" in impossible_dos.data_quality_flags

    negative_billed = _claim(db, "H09", "1008")
    assert negative_billed.billed_amount_cents == -100000
    assert {"INVALID_AMOUNT", "EXPECTED_EXCEEDS_BILLED"} <= set(negative_billed.data_quality_flags)

    garbage_billed = _claim(db, "H09", "1009")
    assert garbage_billed.billed_amount_cents == 0
    assert garbage_billed.expected_amount_cents == 75000
    assert "INVALID_AMOUNT" in garbage_billed.data_quality_flags

    undated = _claim(db, "H09", "1010")
    assert undated.source_created_at == datetime(1900, 1, 1)
    assert "INVALID_CREATED_AT" in undated.data_quality_flags


def test_unknown_account_claim_is_kept_under_placeholder_and_heals(db, two_weeks):
    claim = _claim(db, "H99", "2001")
    assert claim is not None
    assert "UNKNOWN_ACCOUNT" in claim.data_quality_flags
    placeholder = db.get(Account, "H99")
    assert placeholder.hospital_name == "Unknown account H99"
    # Its payment and activity are not orphaned.
    (pmt,) = _payment(db, "PMT-900007")
    assert pmt.claim_id == claim.id and pmt.is_unmatched is False
    assert db.scalar(select(func.count(Activity.id)).where(Activity.claim_id == claim.id)) == 1

    # A later accounts file supplies the real hospital: the flag clears.
    import_csv_inputs(
        db,
        [
            CsvInput(
                category="accounts",
                filename="accounts.csv",
                content=b"account_id,hospital_name,city,state\nh99,Hill Country Medical,Kerrville,TX\n",
            )
        ],
        source="cli",
    )
    db.refresh(claim)
    assert db.get(Account, "H99").hospital_name == "Hill Country Medical"
    assert "UNKNOWN_ACCOUNT" not in claim.data_quality_flags


def test_only_missing_identity_rejects_a_claim(two_weeks, db):
    _, week2 = two_weeks
    assert week2.summary["claims_inserted"] == 11  # H09 x10 + H99
    assert week2.summary["claims_skipped_error"] == 1  # H01 with blank claim_number
    assert "BLANK_CLAIM_NUMBER" in _codes_for(db, week2, "H01/(blank)")


def test_resent_newer_version_with_lowercase_status_updates_and_bumps_once(db, two_weeks):
    claim = _claim(db, "H08", "6362939")
    assert claim.status == "In Review"
    assert claim.source_created_at == datetime(2026, 12, 5, 9, 0)
    assert claim.version == 1


def test_denied_final_is_never_reopened_by_lowercase_resend(db, two_weeks):
    _, week2 = two_weeks
    claim = _claim(db, "H07", "437517A")
    assert claim.status == "Denied - Final"
    assert "DENIED_FINAL_CSV_STATUS_PRESERVED" in _codes_for(db, week2, "H07/437517A")


def test_dirty_payer_spelling_matches_and_never_renames(db, two_weeks):
    pioneer = db.scalars(
        select(Payer).where(Payer.normalized_key == "PIONEER MUTUAL HEALTH")
    ).all()
    assert len(pioneer) == 1
    assert pioneer[0].name == "Pioneer Mutual Health"
    assert _claim(db, "H09", "1001").payer_id == pioneer[0].id


def test_identical_resend_does_not_bump_version(db, two_weeks):
    _, week2 = two_weeks
    resent = _claim(db, "H03", "8148451")
    assert resent.version == 0
    assert week2.summary["claims_updated"] == 3
    assert week2.summary["claims_changed"] == 2  # H08 status change, H07 created_at only


def test_payment_dates_parse_and_bad_dates_are_held_not_dropped(db, two_weeks):
    (dec2,) = _payment(db, "PMT-900001")
    assert dec2.payment_date == date(2026, 12, 2)
    assert dec2.is_unmatched is False
    assert dec2.claim_id == _claim(db, "H09", "1001").id

    (two_digit_year,) = _payment(db, "PMT-900003")
    assert two_digit_year.payment_date == date(2026, 12, 4)
    assert two_digit_year.account_id == "H09"
    assert two_digit_year.is_unmatched is False

    (iso_time,) = _payment(db, "PMT-900008")
    assert iso_time.payment_date == date(2026, 12, 5)

    (bad_date,) = _payment(db, "PMT-900002")
    assert bad_date.is_unmatched is True and bad_date.claim_id is None
    assert bad_date.data_quality_flags == ["INVALID_PAYMENT_DATE"]
    assert bad_date.amount_cents == 30000


def test_blank_reference_payment_is_held(db, two_weeks):
    (blank_ref,) = _payment(db, "")
    assert blank_ref.amount_cents == 25000
    assert blank_ref.is_unmatched is True
    assert blank_ref.data_quality_flags == ["MISSING_PAYMENT_REFERENCE"]


def test_negative_and_zero_payments_are_held_out_of_verified_cash(db, two_weeks):
    (negative,) = _payment(db, "PMT-900004")
    (zero,) = _payment(db, "PMT-900005")
    assert negative.is_unmatched is True and negative.data_quality_flags == ["NEGATIVE_PAYMENT"]
    assert zero.is_unmatched is True and zero.data_quality_flags == ["ZERO_PAYMENT"]

    claim = _claim(db, "H09", "1006")
    detail = get_claim_detail(db, claim.id, today=FIXED_TEST_TODAY)
    assert detail.paid_amount_cents == 0
    assert detail.remaining_owed_cents == claim.expected_amount_cents == 150000


def test_unparseable_payment_amount_is_rejected_with_issue(db, two_weeks):
    _, week2 = two_weeks
    assert _payment(db, "PMT-900010") == []
    assert "INVALID_PAYMENT_AMOUNT" in _codes_for(db, week2, "H09/1001/PMT-900010")
    assert week2.summary["payments_rejected"] == 1


def test_duplicate_reference_dedupes_identical_and_holds_conflicts(db, two_weeks):
    _, week2 = two_weeks
    # Identical re-send: still one row, existing PMT-243161 behaviour.
    (pmt_161,) = _payment(db, "PMT-243161")
    assert pmt_161.amount_cents == 278055

    # Same reference, different amount: first payment untouched, conflict held.
    original, conflict = _payment(db, "PMT-243026")
    assert original.amount_cents == 166066 and original.is_unmatched is False
    assert conflict.amount_cents == 199999
    assert conflict.is_unmatched is True and conflict.claim_id is None
    assert conflict.data_quality_flags == ["PAYMENT_REFERENCE_CONFLICT"]

    # Same reference, different account.
    original_058, conflict_058 = _payment(db, "PMT-243058")
    assert original_058.account_id == "H02" and original_058.is_unmatched is False
    assert conflict_058.account_id == "H03"
    assert conflict_058.data_quality_flags == ["PAYMENT_REFERENCE_CONFLICT"]

    assert week2.summary["payments_skipped_duplicate"] == 1
    assert week2.summary["payments_conflicts"] == 2
    messages = [i.message for i in _issues(db, week2) if i.code == "PAYMENT_REFERENCE_CONFLICT"]
    assert any("amount" in m for m in messages)
    assert any("account" in m for m in messages)


def test_trailing_empty_cell_and_excel_float_claim_numbers_match(db, two_weeks):
    (trailing,) = _payment(db, "PMT-900009")
    assert trailing.claim_id == _claim(db, "H09", "1005").id
    (excel,) = _payment(db, "PMT-900006")
    assert excel.claim_id == _claim(db, "H09", "1007").id


def test_dashboard_totals_after_unseen_week(db, two_weeks):
    dash = compute_recovery_dashboard(db, month=None, calendar_month="2026-12")
    assert dash.total_matched_recovered_cents == SAMPLE_MATCHED_CENTS + NEW_MATCHED_CENTS
    months = {b.month: b for b in dash.recovery_over_time}
    assert months["2026-11"].amount_cents == SAMPLE_NOV_CENTS
    assert months["2026-11"].payment_count == 12
    assert months["2026-12"].amount_cents == NEW_MATCHED_CENTS
    # Held rows are all in quarantine: sample orphan + 6 held this week.
    held_refs = sorted(i.reference_normalized for i in dash.unmatched_quarantine.items)
    assert held_refs == sorted(
        ["PMT-243142", "PMT-900002", "", "PMT-900004", "PMT-900005", "PMT-243026", "PMT-243058"]
    )


def test_activity_variants_are_normalized_and_unknown_types_rejected(db, two_weeks):
    _, week2 = two_weeks

    def types_for(cn: str) -> list[str]:
        claim = _claim(db, "H09", cn)
        return [a.type for a in db.scalars(select(Activity).where(Activity.claim_id == claim.id))]

    assert types_for("1001") == ["Call"]
    assert types_for("1002") == ["Email"]
    assert types_for("1003") == ["Call"]  # Phone synonym, Dec 3, 2026 date
    assert types_for("1004") == []  # Fax: rejected
    assert types_for("1007") == ["Note"]
    assert "INVALID_ACTIVITY_TYPE" in _codes_for(db, week2, "H09/1004")
    assert "ACTIVITY_TYPE_NORMALIZED" in _codes_for(db, week2, "H09/1003")
    assert week2.summary["activities_inserted"] == 5


def test_reimporting_unseen_week_is_idempotent(db, two_weeks):
    versions = {c.id: c.version for c in db.scalars(select(Claim))}
    payments = db.scalar(select(func.count(Payment.id)))
    activities = db.scalar(select(func.count(Activity.id)))

    again = import_directory(db, UNSEEN_DIR, source="cli")
    assert again.summary["claims_inserted"] == 0
    assert again.summary["claims_changed"] == 0
    assert again.summary["payments_matched"] == 0
    assert again.summary["payments_unmatched"] == 0
    assert again.summary["payments_reconciled"] == 0  # held rows never auto-link
    assert again.summary["activities_inserted"] == 0
    assert db.scalar(select(func.count(Payment.id))) == payments
    assert db.scalar(select(func.count(Activity.id))) == activities
    assert {c.id: c.version for c in db.scalars(select(Claim))} == versions


def test_sample_reimport_leaves_versions_unchanged(db):
    import_directory(db, DATA_DIR, source="cli")
    before = {c.id: c.version for c in db.scalars(select(Claim))}
    batch = import_directory(db, DATA_DIR, source="cli")
    assert batch.summary["claims_changed"] == 0
    assert {c.id: c.version for c in db.scalars(select(Claim))} == before
    assert set(before.values()) == {0}


def test_legacy_lowercase_account_id_is_matched_case_insensitively(db):
    import_directory(db, DATA_DIR, source="cli")
    db.add(Account(id="h10", hospital_name="Legacy Lowercase", city="X", state="TX"))
    db.commit()
    csv = (
        "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
        "expected_amount,denial_date,denial_received_date,denial_reason,status,next_follow_up,"
        "created_at\n"
        "H10,5001,PT-1,Pioneer Mutual Health,2026-09-01,100,50,2026-10-01,2026-10-02,x,New,,"
        "2026-12-01T00:00\n"
    ).encode()
    import_csv_inputs(db, [CsvInput("claims", "claims.csv", csv)], source="cli")
    claim = _claim(db, "h10", "5001")
    assert claim is not None
    assert "UNKNOWN_ACCOUNT" not in claim.data_quality_flags
    assert db.get(Account, "H10") is None


def test_header_variants_and_cp1252_files_are_accepted(db):
    content = (
        "Account ID,Hospital Name,City,State\r\nH20,Caf\xe9 Medical,San Jos\xe9,CA\r\n"
    ).encode("cp1252")
    batch = import_csv_inputs(db, [CsvInput("accounts", "accounts.csv", content)], source="cli")
    assert batch.summary["accounts_inserted"] == 1
    assert db.get(Account, "H20").hospital_name == "Café Medical"


def test_directory_errors_do_not_leak_server_paths(db, tmp_path):
    with pytest.raises(ImportValidationError) as missing:
        import_directory(db, tmp_path / "nope")
    with pytest.raises(ImportValidationError) as empty:
        import_directory(db, tmp_path)
    for exc in (missing.value, empty.value):
        assert str(tmp_path) not in str(exc)
        assert tmp_path.name not in str(exc)


def test_alembic_payment_identity_migration_backfills_and_round_trips(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    backend_dir = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "a9c3e7f1b246")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO payments (account_id, raw_claim_number, normalized_claim_number, "
                    "payment_date, amount_cents, reference_raw, reference_normalized, "
                    "is_unmatched, created_at) VALUES ('H01', '7', '7', '2026-11-01', 100, "
                    "'PMT-1', 'PMT-1', 0, '2026-11-01 00:00:00')"
                )
            )
        command.upgrade(cfg, "b7d2e4f6a8c1")
        with engine.connect() as conn:
            key, flags = conn.execute(
                text("SELECT source_key, data_quality_flags FROM payments")
            ).one()
        from app.services.normalization import payment_source_key

        assert key == payment_source_key(
            reference_normalized="PMT-1",
            account_id="H01",
            normalized_claim_number="7",
            amount_cents=100,
            date_key="2026-11-01",
        )
        assert flags == "[]"
        indexes = {i["name"]: i for i in inspect(engine).get_indexes("payments")}
        assert indexes["ix_payments_reference_normalized"]["unique"] == 0
        assert indexes["ix_payments_source_key"]["unique"] == 1

        command.downgrade(cfg, "a9c3e7f1b246")
        cols = {c["name"] for c in inspect(engine).get_columns("payments")}
        assert "source_key" not in cols and "data_quality_flags" not in cols
    finally:
        engine.dispose()


def test_alembic_payment_identity_downgrade_refuses_shared_references(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect, text

    backend_dir = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "b7d2e4f6a8c1")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            for source_key, amount, flags in (
                ("PMT-9|a", 100, "[]"),
                ("PMT-9|b", 250, '["PAYMENT_REFERENCE_CONFLICT"]'),
            ):
                conn.execute(
                    text(
                        "INSERT INTO payments (account_id, raw_claim_number, "
                        "normalized_claim_number, payment_date, amount_cents, reference_raw, "
                        "reference_normalized, source_key, data_quality_flags, is_unmatched, "
                        "created_at) VALUES ('H01', '7', '7', '2026-11-01', :amount, 'PMT-9', "
                        "'PMT-9', :key, :flags, 1, '2026-11-01 00:00:00')"
                    ),
                    {"amount": amount, "key": source_key, "flags": flags},
                )
            ids = [row[0] for row in conn.execute(text("SELECT id FROM payments ORDER BY id"))]

        with pytest.raises(RuntimeError) as exc:
            command.downgrade(cfg, "a9c3e7f1b246")
        message = str(exc.value)
        assert "PMT-9" in message
        assert all(str(i) in message for i in ids)

        # Nothing was dropped or changed.
        cols = {c["name"] for c in inspect(engine).get_columns("payments")}
        assert {"source_key", "data_quality_flags"} <= cols
        with engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM payments")).scalar() == 2
    finally:
        engine.dispose()
