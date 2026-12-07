"""Tests for CSV importer, data traps, idempotency, and week-2 reconciliation."""

from datetime import date, datetime
from io import BytesIO
import json
import logging

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import func, select

from app.api.imports import _read_csv
from app.core.phi import contains_phi
from app.models.account import Account
from app.models.activity import Activity
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.history import ClaimStatusHistory
from app.models.payer import Payer
from app.models.importing import ImportBatch, ImportIssue
from app.models.payment import Payment
from app.services.importer import (
    CsvInput,
    classify_csv_headers,
    classify_csv_payload,
    import_csv_inputs,
    import_directory,
)
from app.services.normalization import parse_datetime_flexible
from tests.conftest import DATA_DIR


def test_sample_data_traps_and_idempotent_reimport(db):
    batch1 = import_directory(db, DATA_DIR, source="cli")
    assert batch1.summary["accounts_inserted"] == 8
    assert batch1.summary["claims_inserted"] == 63
    assert batch1.summary["claims_skipped_stale"] == 2  # H07/437517a and H02/001895285
    assert batch1.summary["payments_matched"] == 13
    assert batch1.summary["payments_unmatched"] == 1
    assert batch1.summary["payments_skipped_duplicate"] == 2  # triple PMT-243161
    assert batch1.summary["activities_inserted"] == 135

    assert db.scalar(select(func.count(Account.id))) == 8
    assert db.scalar(select(func.count(Claim.id))) == 63
    assert db.scalar(select(func.count(Payment.id))) == 14
    assert db.scalar(select(func.count(Activity.id))) == 135

    # Composite key: 7837256 exists for both H01 and H04
    h01_783 = db.scalar(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "7837256")
    )
    h04_783 = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7837256")
    )
    assert h01_783 is not None and h04_783 is not None
    assert h01_783.id != h04_783.id

    # Claim number normalization + newer source_created_at wins
    h02_189 = db.scalar(
        select(Claim).where(Claim.account_id == "H02", Claim.normalized_claim_number == "1895285")
    )
    assert h02_189 is not None
    assert h02_189.status == "Appealed"
    assert h02_189.expected_amount_cents == 658813

    h07_437 = db.scalar(
        select(Claim).where(Claim.account_id == "H07", Claim.normalized_claim_number == "437517A")
    )
    assert h07_437 is not None
    assert h07_437.status == "Denied - Final"
    assert h07_437.source_created_at == datetime(2026, 9, 28, 8, 45)

    # Triple PMT-243161 stored once
    pmts_243161 = db.scalars(
        select(Payment).where(Payment.reference_normalized == "PMT-243161")
    ).all()
    assert len(pmts_243161) == 1
    assert pmts_243161[0].amount_cents == 278055

    # Orphan payment PMT-243142
    orphan = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-243142"))
    assert orphan is not None
    assert orphan.claim_id is None
    assert orphan.is_unmatched is True
    assert orphan.amount_cents == 150000

    # Sentinel / blank denial_received_date -> NULL appeal_deadline + flag
    for acc_id, cn in [("H03", "8074056"), ("H01", "4582760"), ("H03", "9526367")]:
        c = db.scalar(
            select(Claim).where(Claim.account_id == acc_id, Claim.normalized_claim_number == cn)
        )
        assert c is not None
        assert c.denial_received_date is None
        assert c.appeal_deadline is None
        assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in c.data_quality_flags

    # Impossible chronological dates ingested with flag
    for acc_id, cn in [("H05", "5918666"), ("H06", "4192503"), ("H02", "3292609")]:
        c = db.scalar(
            select(Claim).where(Claim.account_id == acc_id, Claim.normalized_claim_number == cn)
        )
        assert c is not None
        assert "IMPOSSIBLE_DATE_ORDER" in c.data_quality_flags

    # Payer normalization + Unknown Payer
    unknown_payer = db.scalar(select(Payer).where(Payer.is_unknown.is_(True)))
    assert unknown_payer is not None
    assert unknown_payer.name == "Unknown Payer"
    bluebonnet_rows = db.scalars(
        select(Payer).where(Payer.normalized_key == "BLUEBONNET EMPLOYEE HEALTH")
    ).all()
    assert len(bluebonnet_rows) == 1

    # Status vs cash flags
    paid_no_cash = db.scalar(
        select(Claim).where(Claim.account_id == "H08", Claim.normalized_claim_number == "3550469")
    )
    assert "PAID_WITHOUT_PAYMENT" in paid_no_cash.data_quality_flags

    paid_still_open = db.scalar(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "7657979")
    )
    assert "FULLY_PAID_STILL_OPEN" in paid_still_open.data_quality_flags

    pmt_final = db.scalar(
        select(Claim).where(Claim.account_id == "H03", Claim.normalized_claim_number == "4275786")
    )
    assert "PAYMENT_ON_FINAL_DENIAL" in pmt_final.data_quality_flags

    # Activity type/note mismatch is preserved verbatim (H02/9561460 Call with 'Emailed...')
    h02_956 = db.scalar(
        select(Claim).where(Claim.account_id == "H02", Claim.normalized_claim_number == "9561460")
    )
    act_mismatch = db.scalar(select(Activity).where(Activity.claim_id == h02_956.id))
    assert act_mismatch.type == "Call"
    assert act_mismatch.note.startswith("Emailed")

    # Idempotent double-import
    batch2 = import_directory(db, DATA_DIR, source="cli")
    assert batch2.summary["claims_inserted"] == 0
    assert batch2.summary["payments_matched"] == 0
    assert batch2.summary["payments_unmatched"] == 0
    assert batch2.summary["activities_inserted"] == 0
    assert db.scalar(select(func.count(Claim.id))) == 63
    assert db.scalar(select(func.count(Payment.id))) == 14
    assert db.scalar(select(func.count(Activity.id))) == 135

    # Zero PHI in audit_logs
    for log in db.scalars(select(AuditLog)).all():
        serialized = json.dumps(log.details or {})
        assert not contains_phi(serialized)


def test_synthetic_week2_reconciliation_versioning_and_analyst_preservation(db):
    import_directory(db, DATA_DIR, source="cli")

    # Simulate analyst manually editing status and adding note on H08/6362939
    target_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H08", Claim.normalized_claim_number == "6362939")
    )
    assert target_claim is not None
    target_claim.status = "In Review"
    db.add(
        ClaimStatusHistory(
            claim_id=target_claim.id,
            changed_by_user_id=1,
            previous_status="New",
            new_status="In Review",
            reason="Analyst took ownership",
            source="manual",
        )
    )
    db.add(
        Activity(
            claim_id=target_claim.id,
            user_id=1,
            author_name="K. Nguyen",
            activity_date=date(2026, 12, 7),
            type="Note",
            note="Manual analyst follow-up note",
            source="manual",
        )
    )
    db.commit()

    # Week-2 CSV (with UTF-8 BOM and blank line):
    # 1) H02/7837256 arrives -> reconciles orphan PMT-243142 ($1,500.00)
    # 2) H08/6362939 newer created_at updates expected_amount, preserves manual status 'In Review'
    # 3) H01/7837256 older created_at (2026-08-01) is rejected as stale
    week2_claims_csv = (
        "\ufeffaccount_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
        "expected_amount,denial_date,denial_received_date,denial_reason,status,next_follow_up,created_at\n"
        "\n"
        "H02,007837256,PT-99001,Pioneer Mutual Health,2026-09-01,$5000.00,$1500.00,2026-10-01,2026-10-15,Coding mismatch,Appealed,2026-12-15,2026-12-08T09:00\n"
        "H08,6362939,PT-19766,Crescent Benefit Plans,2026-08-24,51573.89,26000.00,2026-10-01,2026-10-27,Coding mismatch,New,2026-12-18,2026-12-08T10:00\n"
        "H01,7837256,PT-61198,Pioneer Mutual Health,2026-06-30,12774.31,99999.99,2026-08-01,2026-08-29,Coding mismatch,New,2026-11-28,2026-08-01T08:00\n"
    ).encode("utf-8")

    batch_w2 = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="week2_claims.csv", content=week2_claims_csv)],
        source="api",
    )

    assert batch_w2.summary["claims_inserted"] == 1
    assert batch_w2.summary["claims_updated"] == 1
    assert batch_w2.summary["claims_skipped_stale"] == 1
    assert batch_w2.summary["payments_reconciled"] == 1

    # Orphan payment PMT-243142 is now matched to H02/7837256
    h02_783 = db.scalar(
        select(Claim).where(Claim.account_id == "H02", Claim.normalized_claim_number == "7837256")
    )
    assert h02_783 is not None
    pmt_orphan = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-243142"))
    assert pmt_orphan.is_unmatched is False
    assert pmt_orphan.claim_id == h02_783.id
    assert "FULLY_PAID_STILL_OPEN" in h02_783.data_quality_flags

    # Newer version updated expected_amount, preserved analyst status & manual note
    db.refresh(target_claim)
    assert target_claim.expected_amount_cents == 2600000
    assert target_claim.status == "In Review"
    assert target_claim.version >= 1
    manual_acts = db.scalars(
        select(Activity).where(Activity.claim_id == target_claim.id, Activity.source == "manual")
    ).all()
    assert len(manual_acts) == 1

    # Stale H01/7837256 was not overwritten
    h01_783 = db.scalar(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "7837256")
    )
    assert h01_783.expected_amount_cents == 664264


def test_api_imports_auth_validation_and_size_limit(client, auth_client, test_settings, caplog):
    # Unauthenticated import endpoints return 401
    assert client.post("/api/imports/dir").status_code == 401
    assert client.get("/api/imports/batches").status_code == 401

    # Authenticated multipart upload of all 4 CSVs works
    files = [
        ("files", ("accounts.csv", (DATA_DIR / "accounts.csv").read_bytes(), "text/csv")),
        ("files", ("claims.csv", (DATA_DIR / "claims.csv").read_bytes(), "text/csv")),
        ("files", ("payments.csv", (DATA_DIR / "payments.csv").read_bytes(), "text/csv")),
        ("files", ("activities.csv", (DATA_DIR / "activities.csv").read_bytes(), "text/csv")),
    ]
    resp = auth_client.post("/api/imports", files=files)
    assert resp.status_code == 200
    data = resp.json()
    assert data["summary"]["claims_inserted"] == 63
    assert data["files_processed"] == [
        "accounts.csv",
        "claims.csv",
        "payments.csv",
        "activities.csv",
    ]
    batch_log, = [record for record in caplog.records if record.name == "app.api.imports"]
    assert batch_log.levelno == logging.INFO
    assert f"id={data['id']} source=api counts=" in batch_log.getMessage()
    assert "accounts.csv" not in batch_log.getMessage()

    missing = auth_client.post("/api/imports")
    assert missing.status_code == 422
    assert missing.json() == {"detail": "At least one CSV file is required"}

    duplicate = auth_client.post("/api/imports", files=[*files, files[0]])
    assert duplicate.status_code == 422
    assert duplicate.json() == {"detail": "Duplicate CSV category provided: accounts"}

    # Missing required columns returns 422
    bad_csv = b"account_id,hospital_name\nH99,Test Hospital\n"
    bad_resp = auth_client.post(
        "/api/imports",
        files=[("files", ("accounts.csv", bad_csv, "text/csv"))],
    )
    assert bad_resp.status_code == 422

    # Oversized upload returns 413
    test_settings.max_upload_file_bytes = 50
    big_resp = auth_client.post(
        "/api/imports",
        files=[("files", ("accounts.csv", (DATA_DIR / "accounts.csv").read_bytes(), "text/csv"))],
    )
    assert big_resp.status_code == 413
    assert big_resp.json() == {"detail": "File accounts.csv exceeds max upload limit (50 bytes)"}


def test_upload_openapi_declares_files(client):
    spec = client.get("/openapi.json").json()
    body = spec["paths"]["/api/imports"]["post"]["requestBody"]
    assert body["required"]
    reference = body["content"]["multipart/form-data"]["schema"]["$ref"].split("/")[-1]
    files = spec["components"]["schemas"][reference]["properties"]["files"]
    assert files["type"] == "array"
    assert files["items"]["format"] == "binary"


def test_upload_reads_only_one_byte_past_limit_when_size_is_unknown():
    with BytesIO(b"x" * 1000) as stream:
        upload = UploadFile(stream, filename="accounts.csv")
        with pytest.raises(HTTPException) as error:
            _read_csv(upload, "accounts.csv", 50)
        assert error.value.status_code == 413
        assert stream.tell() == 51


def test_api_directory_import_requires_admin(auth_client, db):
    response = auth_client.post("/api/imports/dir")
    assert response.status_code == 403
    assert response.json() == {"detail": "Admin access required"}
    assert db.scalar(select(func.count(ImportBatch.id))) == 0


def test_api_directory_import_path_validation(client, db, tmp_path, monkeypatch):
    login = client.post(
        "/api/auth/login",
        json={"email": "admin@erisarecovery.com", "password": "AdminDemo!1"},
    )
    assert login.status_code == 200
    monkeypatch.chdir(DATA_DIR.parent)
    outside_csv = tmp_path / "accounts.csv"
    outside_csv.write_bytes((DATA_DIR / "accounts.csv").read_bytes())

    invalid_paths = [
        (tmp_path, "Import path must be the default data directory or a subdirectory of the repository."),
        (DATA_DIR / ".." / "..", "Import path must be the default data directory or a subdirectory of the repository."),
        (DATA_DIR / "missing", "Import path is not an existing directory."),
        (DATA_DIR / "accounts.csv", "Import path is not an existing directory."),
    ]
    for path, detail in invalid_paths:
        response = client.post("/api/imports/dir", json={"path": str(path)})
        assert response.status_code == 422
        assert response.json() == {"detail": detail}
    assert db.scalar(select(func.count(ImportBatch.id))) == 0

    for payload in (None, {}, {"path": None}, {"path": "  "}, {"path": str(DATA_DIR)}):
        response = client.post("/api/imports/dir", json=payload)
        assert response.status_code == 200
        assert response.json()["files_processed"] == [
            "accounts.csv", "claims.csv", "payments.csv", "activities.csv"
        ]


CLAIMS_HEADER = (
    "account_id,claim_number,patient_ref,payer_name,date_of_service,billed_amount,"
    "expected_amount,denial_date,denial_received_date,denial_reason,status,next_follow_up,created_at"
)


def test_blank_claim_keys_utc_offsets_and_malformed_rows(db):
    import_directory(db, DATA_DIR, source="cli")
    claim_count_before = db.scalar(select(func.count(Claim.id)))
    matched_before = db.scalar(
        select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(Payment.is_unmatched.is_(False))
    )

    utc_first = (
        f"{CLAIMS_HEADER}\n"
        "H01,UTC900,PT-UTC,Pioneer Mutual Health,2026-09-01,$100.00,$80.00,2026-10-01,2026-10-15,"
        "Coding mismatch,New,2026-12-15,2026-12-08T09:00:00Z\n"
    ).encode("utf-8")
    batch_utc = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="utc_v1_claims.csv", content=utc_first)],
        source="cli",
    )
    assert batch_utc.summary["claims_inserted"] == 1
    utc_claim = db.scalar(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "UTC900")
    )
    assert utc_claim.source_created_at == parse_datetime_flexible("2026-12-08T09:00:00Z")
    assert utc_claim.expected_amount_cents == 8000

    utc_stale = (
        f"{CLAIMS_HEADER}\n"
        "H01,UTC900,PT-UTC,Pioneer Mutual Health,2026-09-01,$100.00,$999.00,2026-10-01,2026-10-15,"
        "Coding mismatch,New,2026-12-15,2026-12-08T10:00:00+02:00\n"
    ).encode("utf-8")
    batch_stale = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="utc_v2_claims.csv", content=utc_stale)],
        source="cli",
    )
    assert batch_stale.summary["claims_skipped_stale"] == 1
    db.refresh(utc_claim)
    assert utc_claim.expected_amount_cents == 8000

    messy = (
        f"{CLAIMS_HEADER}\n"
        "H01,,PT-BLANK-A,Pioneer Mutual Health,2026-09-01,$500.00,$400.00,2026-10-01,2026-10-15,"
        "Coding mismatch,New,2026-12-15,2026-12-08T12:00:00Z\n"
        "H01,  ,PT-BLANK-B,Pioneer Mutual Health,2026-09-01,$500.00,$400.00,2026-10-01,2026-10-15,"
        "Coding mismatch,New,2026-12-15,2026-12-08T12:00:00Z\n"
        "H01,KEEP900,PT-KEEP,Pioneer Mutual Health,2026-09-01,$120.00,$90.00,2026-10-01,2026-10-15,"
        "Coding mismatch,New,2026-12-15,2026-12-08T12:00:00Z\n"
        "H01,WIDE900,PT-WIDE,Pioneer Mutual Health,2026-09-01,$120.00,$90.00,2026-10-01,2026-10-15,"
        "Coding mismatch,New,2026-12-15,2026-12-08T12:00:00Z,extra-column\n"
    ).encode("utf-8")
    payments = (
        "account_id,claim_number,payment_date,amount,reference\n"
        "H01,,2026-11-01,400.00,PMT-BLANK-KEY\n"
        "H01,KEEP900,2026-11-01,Infinity,PMT-INF\n"
        "H01,KEEP900,2026-11-02,10.00,PMT-KEEP-OK\n"
    ).encode("utf-8")
    batch_messy = import_csv_inputs(
        db,
        [
            CsvInput(category="claims", filename="messy_claims.csv", content=messy),
            CsvInput(category="payments", filename="messy_payments.csv", content=payments),
        ],
        source="cli",
    )
    assert batch_messy.summary["claims_inserted"] == 1
    assert batch_messy.summary["claims_skipped_error"] >= 3
    codes = {i.code for i in db.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch_messy.id))}
    assert "BLANK_CLAIM_NUMBER" in codes
    assert "EXTRA_CSV_FIELDS" in codes
    assert "INVALID_PAYMENT_AMOUNT" in codes

    blank_claims = db.scalars(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "")
    ).all()
    assert blank_claims == []
    keep = db.scalar(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "KEEP900")
    )
    assert keep is not None
    blank_pmt = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-BLANK-KEY"))
    assert blank_pmt is not None
    assert blank_pmt.is_unmatched is True
    assert blank_pmt.claim_id is None
    inf_pmt = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-INF"))
    assert inf_pmt is None
    ok_pmt = db.scalar(select(Payment).where(Payment.reference_normalized == "PMT-KEEP-OK"))
    assert ok_pmt is not None
    assert ok_pmt.claim_id == keep.id
    assert db.scalar(select(func.count(Claim.id))) == claim_count_before + 2
    matched_after = db.scalar(
        select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(Payment.is_unmatched.is_(False))
    )
    assert matched_after == matched_before + 1000


def test_header_based_classification_and_denied_final_csv_lock(db, auth_client):
    accounts = (DATA_DIR / "accounts.csv").read_bytes()
    assert classify_csv_headers(accounts) == "accounts"
    assert classify_csv_payload("weekly_export.csv", accounts) == "accounts"

    files = [
        ("files", ("hospital_list.csv", accounts, "text/csv")),
        ("files", ("denials.csv", (DATA_DIR / "claims.csv").read_bytes(), "text/csv")),
        ("files", ("remits.csv", (DATA_DIR / "payments.csv").read_bytes(), "text/csv")),
        ("files", ("followups.csv", (DATA_DIR / "activities.csv").read_bytes(), "text/csv")),
    ]
    resp = auth_client.post("/api/imports", files=files)
    assert resp.status_code == 200
    assert resp.json()["summary"]["claims_inserted"] == 63

    reopen_csv = (
        f"{CLAIMS_HEADER}\n"
        "H07,437517A,PT-40098,Lone Star Health Plan,2026-07-24,82467.05,36285.50,2026-08-22,"
        "2026-09-21,Timely filing,In Review,,2026-12-01T08:45\n"
    ).encode("utf-8")
    batch = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="week2_claims.csv", content=reopen_csv)],
        source="cli",
    )
    codes = {i.code for i in db.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch.id))}
    assert "DENIED_FINAL_CSV_STATUS_PRESERVED" in codes
    locked = db.scalar(
        select(Claim).where(Claim.account_id == "H07", Claim.normalized_claim_number == "437517A")
    )
    assert locked.status == "Denied - Final"

    listed = auth_client.get("/api/imports/batches")
    assert listed.status_code == 200
    batches = listed.json()
    assert len(batches) >= 1
    assert "issues" in batches[0]


def test_unparseable_denial_received_date_keeps_claim(db):
    import_directory(db, DATA_DIR, source="cli")
    garbage = (
        f"{CLAIMS_HEADER}\n"
        "H01,NA9001,PT-NA,Pioneer Mutual Health,2026-09-01,$100.00,$80.00,2026-10-01,"
        "n/a,Coding mismatch,New,2026-12-15,2026-12-08T12:00:00Z\n"
    ).encode("utf-8")
    batch = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="garbage_drd_claims.csv", content=garbage)],
        source="cli",
    )
    claim = db.scalar(
        select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == "NA9001")
    )
    assert claim is not None
    assert claim.denial_received_date is None
    assert claim.appeal_deadline is None
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in claim.data_quality_flags
    assert batch.summary["claims_inserted"] == 1


def test_unseen_weekly_csv_bad_rows_are_row_level(db):
    import_directory(db, DATA_DIR, source="cli")
    claims_before = db.scalar(select(func.count(Claim.id)))

    # Reordered + extra header columns, one garbage DOS, one garbage denial_date,
    # one garbage denial_received_date, and one clean row in the same file.
    # A bad non-key cell never drops the claim: it is stored NULL and flagged.
    weekly = (
        "status,claim_number,account_id,payer_name,patient_ref,date_of_service,billed_amount,"
        "expected_amount,denial_date,denial_received_date,denial_reason,next_follow_up,created_at,"
        "region,notes_internal\n"
        "New,WK3BADDOS,H01,Pioneer Mutual Health,PT-W1,not-a-date,$100.00,$80.00,2026-10-01,"
        "2026-10-15,Coding mismatch,2026-12-15,2026-12-08T12:00:00Z,TX,x\n"
        "New,WK3BADDEN,H01,Pioneer Mutual Health,PT-W2,2026-09-01,$100.00,$80.00,13/45/2026,"
        "2026-10-15,Coding mismatch,2026-12-15,2026-12-08T12:00:00Z,TX,x\n"
        "New,WK3BADDRD,H01,Pioneer Mutual Health,PT-W3,2026-09-01,$100.00,$80.00,2026-10-01,"
        "pending,Coding mismatch,2026-12-15,2026-12-08T12:00:00Z,TX,x\n"
        "New,WK3GOOD,H01,Pioneer Mutual Health,PT-W4,2026-09-01,$100.00,$80.00,2026-10-01,"
        "2026-10-15,Coding mismatch,2026-12-15,2026-12-08T12:00:00Z,TX,x\n"
    ).encode("utf-8")
    assert classify_csv_headers(weekly) == "claims"

    batch = import_csv_inputs(
        db,
        [CsvInput(category="claims", filename="week3_export.csv", content=weekly)],
        source="cli",
    )
    assert batch.status == "completed"
    assert batch.summary["claims_inserted"] == 4
    assert batch.summary["claims_skipped_error"] == 0
    assert db.scalar(select(func.count(Claim.id))) == claims_before + 4

    def get(cn: str) -> Claim | None:
        return db.scalar(
            select(Claim).where(Claim.account_id == "H01", Claim.normalized_claim_number == cn)
        )

    bad_dos = get("WK3BADDOS")
    assert bad_dos.date_of_service is None
    assert "INVALID_DATE_OF_SERVICE" in bad_dos.data_quality_flags
    bad_den = get("WK3BADDEN")
    assert bad_den.denial_date is None
    assert "INVALID_DENIAL_DATE" in bad_den.data_quality_flags
    drd = get("WK3BADDRD")
    assert drd is not None
    assert drd.appeal_deadline is None
    assert "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE" in drd.data_quality_flags
    good = get("WK3GOOD")
    assert good is not None
    assert good.appeal_deadline is not None
    assert good.data_quality_flags == []

    issues = db.scalars(select(ImportIssue).where(ImportIssue.batch_id == batch.id)).all()
    by_code = {(i.code, i.entity_key) for i in issues}
    assert ("INVALID_DATE_OF_SERVICE", "H01/WK3BADDOS") in by_code
    assert ("INVALID_DENIAL_DATE", "H01/WK3BADDEN") in by_code


def test_detached_matched_payment_relinks_when_claim_id_was_cleared(db):
    import_directory(db, DATA_DIR, source="cli")
    payment = db.scalar(
        select(Payment).where(
            Payment.is_unmatched.is_(False),
            Payment.claim_id.is_not(None),
        )
    )
    assert payment is not None
    account_id = payment.account_id
    claim_number = payment.normalized_claim_number
    payment.claim_id = None
    db.commit()

    batch = import_directory(db, DATA_DIR, source="cli")
    assert batch.summary["payments_reconciled"] >= 1
    db.refresh(payment)
    claim = db.scalar(
        select(Claim).where(
            Claim.account_id == account_id,
            Claim.normalized_claim_number == claim_number,
        )
    )
    assert claim is not None
    assert payment.is_unmatched is False
    assert payment.claim_id == claim.id
