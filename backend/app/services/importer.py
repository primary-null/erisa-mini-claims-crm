"""Idempotent CSV import service used by both CLI and API endpoints."""

from collections import Counter
import csv
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import flag_modified

from app.core.clock import utc_now
from app.models.account import Account
from app.models.activity import Activity
from app.models.claim import Claim
from app.models.history import ClaimStatusHistory
from app.models.importing import ImportBatch, ImportIssue
from app.models.payer import Payer
from app.models.payment import Payment
from app.services.audit import record_audit_log
from app.services.normalization import (
    VALID_ACTIVITY_TYPES,
    VALID_CLAIM_STATUSES,
    evaluate_denial_received_and_deadline,
    merge_claim_flags,
    normalize_payer,
    normalize_payment_reference,
    parse_currency_cents,
    parse_date_flexible,
    parse_datetime_flexible,
    usable_normalized_claim_number,
)

REQUIRED_COLUMNS: dict[str, set[str]] = {
    "accounts": {"account_id", "hospital_name", "city", "state"},
    "claims": {
        "account_id",
        "claim_number",
        "patient_ref",
        "payer_name",
        "date_of_service",
        "billed_amount",
        "expected_amount",
        "denial_date",
        "denial_received_date",
        "denial_reason",
        "status",
        "next_follow_up",
        "created_at",
    },
    "payments": {"account_id", "claim_number", "payment_date", "amount", "reference"},
    "activities": {"account_id", "claim_number", "activity_date", "type", "author", "note"},
}

IMPORT_ORDER = ("accounts", "claims", "payments", "activities")


class ImportValidationError(ValueError):
    """Raised when uploaded/input CSV files fail structural validation."""


@dataclass
class CsvInput:
    """In-memory CSV payload paired with its original filename."""

    category: str
    filename: str
    content: bytes


def classify_csv_filename(filename: str) -> str | None:
    """Determine CSV category from filename stem."""
    lower = Path(filename).name.lower()
    for category in IMPORT_ORDER:
        if category in lower:
            return category
    return None


def classify_csv_headers(content: bytes) -> str | None:
    """Determine CSV category from required header names when the filename is generic."""
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    if not first_line:
        return None
    headers = {h.strip() for h in next(csv.reader(io.StringIO(first_line))) if h and h.strip()}
    matches = [category for category, required in REQUIRED_COLUMNS.items() if required <= headers]
    if len(matches) == 1:
        return matches[0]
    return None


def classify_csv_payload(filename: str, content: bytes, field_name: str | None = None) -> str | None:
    """Prefer filename, then form field, then unique required headers."""
    return (
        classify_csv_filename(filename)
        or (classify_csv_filename(field_name) if field_name else None)
        or classify_csv_headers(content)
    )


def _parse_csv_rows(csv_input: CsvInput) -> list[tuple[int, dict[str, str]]]:
    """Decode UTF-8 BOM CSV, skip blank lines, and validate required headers."""
    try:
        text = csv_input.content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportValidationError(
            f"{csv_input.filename}: file must be valid UTF-8"
        ) from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ImportValidationError(f"{csv_input.filename}: missing CSV header row")

    normalized_headers = [h.strip() for h in reader.fieldnames if h is not None]
    header_set = set(normalized_headers)
    required = REQUIRED_COLUMNS[csv_input.category]
    missing = sorted(required - header_set)
    if missing:
        raise ImportValidationError(
            f"{csv_input.filename}: missing required columns: {', '.join(missing)}"
        )

    rows: list[tuple[int, dict[str, str] | None]] = []
    for row_num, raw_row in enumerate(reader, start=2):
        if None in raw_row or any(isinstance(value, list) for value in raw_row.values()):
            rows.append((row_num, None))
            continue
        cleaned_row = {
            k.strip(): (v if v is not None else "")
            for k, v in raw_row.items()
            if k is not None
        }
        if all(not val.strip() for val in cleaned_row.values()):
            continue
        rows.append((row_num, cleaned_row))
    return rows


def _get_or_create_payer(db: Session, raw_payer_name: str) -> Payer:
    display_name, norm_key, is_unknown = normalize_payer(raw_payer_name)
    payer = db.scalar(select(Payer).where(Payer.normalized_key == norm_key))
    if payer is None:
        payer = Payer(
            name=display_name,
            normalized_key=norm_key,
            is_unknown=is_unknown,
        )
        db.add(payer)
        db.flush()
    elif not payer.is_unknown and display_name != payer.name and not (
        display_name.isupper() or display_name.islower()
    ):
        # Prefer mixed-case canonical display name when encountered
        payer.name = display_name
    return payer


def _matched_paid_cents_for_claim(db: Session, claim_id: int) -> int:
    total = db.scalar(
        select(func.coalesce(func.sum(Payment.amount_cents), 0)).where(
            Payment.claim_id == claim_id,
            Payment.is_unmatched.is_(False),
        )
    )
    return int(total or 0)


def refresh_claim_cash_flags(db: Session, claim: Claim) -> None:
    """Recompute cash-mismatch flags for a claim from its matched payments."""
    paid_cents = _matched_paid_cents_for_claim(db, claim.id)
    claim.data_quality_flags = merge_claim_flags(
        claim.data_quality_flags,
        status=claim.status,
        expected_amount_cents=claim.expected_amount_cents,
        matched_paid_cents=paid_cents,
    )


def _add_issue(
    db: Session,
    *,
    batch: ImportBatch,
    file_name: str,
    row_number: int | None,
    severity: str,
    code: str,
    entity_key: str | None,
    message: str,
) -> None:
    db.add(
        ImportIssue(
            batch=batch,
            file_name=file_name,
            row_number=row_number,
            severity=severity,
            code=code,
            entity_key=entity_key,
            message=message,
        )
    )


def _import_accounts(
    db: Session,
    batch: ImportBatch,
    csv_input: CsvInput,
    summary: dict[str, int],
) -> None:
    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="EXTRA_CSV_FIELDS",
                entity_key=None,
                message="Row has extra columns; skipped.",
            )
            continue
        account_id = row["account_id"].strip()
        if not account_id:
            raise ImportValidationError(f"{csv_input.filename}: blank account_id")
        hospital_name = row["hospital_name"].strip()
        city = row["city"].strip()
        state = row["state"].strip()

        existing = db.get(Account, account_id)
        if existing is None:
            db.add(
                Account(
                    id=account_id,
                    hospital_name=hospital_name,
                    city=city,
                    state=state,
                )
            )
            summary["accounts_inserted"] += 1
        else:
            existing.hospital_name = hospital_name
            existing.city = city
            existing.state = state
            summary["accounts_updated"] += 1
    db.flush()


def _import_claims(
    db: Session,
    batch: ImportBatch,
    csv_input: CsvInput,
    summary: dict[str, int],
) -> set[int]:
    touched_claim_ids: set[int] = set()

    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="EXTRA_CSV_FIELDS",
                entity_key=None,
                message="Row has extra columns; skipped.",
            )
            summary["claims_skipped_error"] += 1
            continue
        account_id = row["account_id"].strip()
        raw_cn = row["claim_number"]
        norm_cn = usable_normalized_claim_number(raw_cn)
        entity_key = f"{account_id}/{norm_cn or '(blank)'}"
        if not norm_cn:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="BLANK_CLAIM_NUMBER",
                entity_key=entity_key,
                message="Blank claim_number cannot be used as a composite key; claim skipped.",
            )
            summary["claims_skipped_error"] += 1
            continue

        if db.get(Account, account_id) is None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="UNKNOWN_ACCOUNT",
                entity_key=entity_key,
                message=f"Account {account_id!r} not found; claim skipped.",
            )
            summary["claims_skipped_error"] += 1
            continue

        try:
            dos = parse_date_flexible(row["date_of_service"])
            billed_cents = parse_currency_cents(row["billed_amount"])
            expected_cents = parse_currency_cents(row["expected_amount"])
            denial_date = parse_date_flexible(row["denial_date"])
            denial_received_date, appeal_deadline, invalid_drd = (
                evaluate_denial_received_and_deadline(row["denial_received_date"])
            )
            next_follow_up = parse_date_flexible(row["next_follow_up"])
            source_created_at = parse_datetime_flexible(row["created_at"])
        except ValueError as exc:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="INVALID_CLAIM_FIELD",
                entity_key=entity_key,
                message=str(exc),
            )
            summary["claims_skipped_error"] += 1
            continue

        incoming_status = row["status"].strip()
        if incoming_status not in VALID_CLAIM_STATUSES:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="INVALID_CLAIM_STATUS",
                entity_key=entity_key,
                message=f"Unknown claim status {incoming_status!r}.",
            )
            summary["claims_skipped_error"] += 1
            continue

        payer = _get_or_create_payer(db, row["payer_name"])
        structural_flags: list[str] = []

        if invalid_drd:
            structural_flags.append("MISSING_OR_INVALID_DENIAL_RECEIVED_DATE")
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="MISSING_OR_INVALID_DENIAL_RECEIVED_DATE",
                entity_key=entity_key,
                message=f"Blank or sentinel denial_received_date ({row['denial_received_date']!r}); appeal_deadline set to NULL.",
            )

        if (denial_date and dos and denial_date < dos) or (
            denial_received_date and denial_date and denial_received_date < denial_date
        ):
            structural_flags.append("IMPOSSIBLE_DATE_ORDER")
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="IMPOSSIBLE_DATE_ORDER",
                entity_key=entity_key,
                message="Chronological date anomaly (denial_date < date_of_service or denial_received_date < denial_date); claim ingested.",
            )

        if payer.is_unknown:
            structural_flags.append("MISSING_PAYER")
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="MISSING_PAYER",
                entity_key=entity_key,
                message="Blank payer_name normalized to Unknown Payer.",
            )

        if expected_cents > billed_cents:
            structural_flags.append("EXPECTED_EXCEEDS_BILLED")
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="EXPECTED_EXCEEDS_BILLED",
                entity_key=entity_key,
                message="expected_amount exceeds billed_amount.",
            )

        if billed_cents <= 0 or expected_cents < 0:
            structural_flags.append("INVALID_AMOUNT")
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="INVALID_AMOUNT",
                entity_key=entity_key,
                message="Non-positive billed_amount or negative expected_amount.",
            )

        existing = db.scalar(
            select(Claim).where(
                Claim.account_id == account_id,
                Claim.normalized_claim_number == norm_cn,
            )
        )

        if existing is None:
            claim = Claim(
                account_id=account_id,
                raw_claim_number=raw_cn.strip(),
                normalized_claim_number=norm_cn,
                patient_ref=row["patient_ref"].strip(),
                payer_id=payer.id,
                date_of_service=dos,
                billed_amount_cents=billed_cents,
                expected_amount_cents=expected_cents,
                denial_date=denial_date,
                denial_received_date=denial_received_date,
                appeal_deadline=appeal_deadline,
                denial_reason=row["denial_reason"].strip(),
                status=incoming_status,
                next_follow_up=next_follow_up,
                source_created_at=source_created_at,
                data_quality_flags=merge_claim_flags(
                    [],
                    structural_flags=structural_flags,
                    status=incoming_status,
                    expected_amount_cents=expected_cents,
                    matched_paid_cents=0,
                ),
            )
            db.add(claim)
            db.flush()
            db.add(
                ClaimStatusHistory(
                    claim_id=claim.id,
                    changed_by_user_id=None,
                    previous_status=None,
                    new_status=incoming_status,
                    reason="Initial CSV import",
                    source="import",
                    changed_at=utc_now(),
                )
            )
            touched_claim_ids.add(claim.id)
            summary["claims_inserted"] += 1
        else:
            if source_created_at < existing.source_created_at:
                _add_issue(
                    db,
                    batch=batch,
                    file_name=csv_input.filename,
                    row_number=row_num,
                    severity="info",
                    code="STALE_CLAIM_VERSION_SKIPPED",
                    entity_key=entity_key,
                    message=(
                        f"Incoming created_at ({source_created_at.isoformat()}) is older than "
                        f"existing ({existing.source_created_at.isoformat()}); skipped."
                    ),
                )
                summary["claims_skipped_stale"] += 1
                continue

            has_manual_override = (
                db.scalar(
                    select(ClaimStatusHistory.id).where(
                        ClaimStatusHistory.claim_id == existing.id,
                        ClaimStatusHistory.source == "manual",
                    )
                )
                is not None
            )

            existing.raw_claim_number = raw_cn.strip()
            existing.patient_ref = row["patient_ref"].strip()
            existing.payer_id = payer.id
            existing.date_of_service = dos
            existing.billed_amount_cents = billed_cents
            existing.expected_amount_cents = expected_cents
            existing.denial_date = denial_date
            existing.denial_received_date = denial_received_date
            existing.appeal_deadline = appeal_deadline
            existing.denial_reason = row["denial_reason"].strip()
            existing.next_follow_up = next_follow_up
            existing.source_created_at = source_created_at

            if has_manual_override:
                if incoming_status != existing.status:
                    _add_issue(
                        db,
                        batch=batch,
                        file_name=csv_input.filename,
                        row_number=row_num,
                        severity="info",
                        code="STATUS_CONFLICT_PRESERVED_ANALYST_STATUS",
                        entity_key=entity_key,
                        message=(
                            f"Preserved analyst status {existing.status!r} instead of CSV status "
                            f"{incoming_status!r}."
                        ),
                    )
            elif incoming_status != existing.status:
                if existing.status == "Denied - Final":
                    _add_issue(
                        db,
                        batch=batch,
                        file_name=csv_input.filename,
                        row_number=row_num,
                        severity="info",
                        code="DENIED_FINAL_CSV_STATUS_PRESERVED",
                        entity_key=entity_key,
                        message=(
                            f"Preserved Denied - Final instead of CSV status {incoming_status!r}. "
                            "An analyst must reopen with a written reason."
                        ),
                    )
                else:
                    prev_status = existing.status
                    existing.status = incoming_status
                    db.add(
                        ClaimStatusHistory(
                            claim_id=existing.id,
                            changed_by_user_id=None,
                            previous_status=prev_status,
                            new_status=incoming_status,
                            reason="Updated by newer CSV import",
                            source="import",
                            changed_at=utc_now(),
                        )
                    )

            paid_cents = _matched_paid_cents_for_claim(db, existing.id)
            existing.data_quality_flags = merge_claim_flags(
                existing.data_quality_flags,
                structural_flags=structural_flags,
                status=existing.status,
                expected_amount_cents=existing.expected_amount_cents,
                matched_paid_cents=paid_cents,
            )
            existing.version = int(existing.version or 0) + 1
            touched_claim_ids.add(existing.id)
            summary["claims_updated"] += 1

    db.flush()
    return touched_claim_ids


def _import_payments(
    db: Session,
    batch: ImportBatch,
    csv_input: CsvInput,
    summary: dict[str, int],
) -> set[int]:
    touched_claim_ids: set[int] = set()

    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="EXTRA_CSV_FIELDS",
                entity_key=None,
                message="Row has extra columns; skipped.",
            )
            continue
        account_id = row["account_id"].strip()
        raw_cn = row["claim_number"]
        usable_cn = usable_normalized_claim_number(raw_cn)
        norm_cn = usable_cn or ""
        raw_ref = row["reference"].strip()
        norm_ref = normalize_payment_reference(raw_ref)
        entity_key = f"{account_id}/{norm_cn or '(blank)'}/{norm_ref}"

        if not norm_ref:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="MISSING_PAYMENT_REFERENCE",
                entity_key=entity_key,
                message="Payment reference is blank; skipped.",
            )
            continue

        existing_payment = db.scalar(
            select(Payment).where(Payment.reference_normalized == norm_ref)
        )
        if existing_payment is not None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="DUPLICATE_PAYMENT_REFERENCE",
                entity_key=norm_ref,
                message=f"Duplicate payment reference {norm_ref!r} ignored.",
            )
            summary["payments_skipped_duplicate"] += 1
            continue

        try:
            payment_date = parse_date_flexible(row["payment_date"])
            if payment_date is None:
                raise ValueError("Missing payment_date")
            amount_cents = parse_currency_cents(row["amount"])
        except ValueError as exc:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="INVALID_PAYMENT_FIELD",
                entity_key=entity_key,
                message=str(exc),
            )
            continue

        claim = None
        if usable_cn:
            claim = db.scalar(
                select(Claim).where(
                    Claim.account_id == account_id,
                    Claim.normalized_claim_number == usable_cn,
                )
            )
        else:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="BLANK_CLAIM_NUMBER",
                entity_key=entity_key,
                message=(
                    "Payment has a blank claim_number; quarantined unmatched and excluded "
                    "from automatic reconciliation."
                ),
            )

        is_unmatched = claim is None
        payment = Payment(
            claim_id=claim.id if claim else None,
            account_id=account_id,
            raw_claim_number=raw_cn.strip(),
            normalized_claim_number=norm_cn,
            payment_date=payment_date,
            amount_cents=amount_cents,
            reference_raw=raw_ref,
            reference_normalized=norm_ref,
            is_unmatched=is_unmatched,
            import_batch_id=batch.id,
        )
        db.add(payment)
        db.flush()

        if is_unmatched:
            summary["payments_unmatched"] += 1
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="UNMATCHED_PAYMENT",
                entity_key=entity_key,
                message=f"Orphan payment {norm_ref} quarantined (no matching claim {account_id}/{norm_cn}).",
            )
        else:
            summary["payments_matched"] += 1
            touched_claim_ids.add(claim.id)

    db.flush()
    return touched_claim_ids


def _reconcile_unmatched_payments(
    db: Session,
    batch: ImportBatch,
    summary: dict[str, int],
) -> set[int]:
    """Auto-link quarantined or detached payments if matching claims now exist."""
    touched_claim_ids: set[int] = set()
    unmatched_payments = db.scalars(
        select(Payment).where(
            or_(Payment.is_unmatched.is_(True), Payment.claim_id.is_(None))
        )
    ).all()

    for payment in unmatched_payments:
        if not payment.normalized_claim_number:
            continue
        claim = db.scalar(
            select(Claim).where(
                Claim.account_id == payment.account_id,
                Claim.normalized_claim_number == payment.normalized_claim_number,
            )
        )
        if claim is not None:
            payment.claim_id = claim.id
            payment.is_unmatched = False
            touched_claim_ids.add(claim.id)
            summary["payments_reconciled"] += 1
            _add_issue(
                db,
                batch=batch,
                file_name="reconciliation",
                row_number=None,
                severity="info",
                code="UNMATCHED_PAYMENT_RECONCILED",
                entity_key=f"{payment.account_id}/{payment.normalized_claim_number}/{payment.reference_normalized}",
                message=f"Auto-linked payment {payment.reference_normalized} to claim {claim.account_id}/{claim.normalized_claim_number}.",
            )
    db.flush()
    return touched_claim_ids


def _import_activities(
    db: Session,
    batch: ImportBatch,
    csv_input: CsvInput,
    summary: dict[str, int],
) -> None:
    occurrence_counter: Counter[tuple[str, str, str, str, str, str]] = Counter()

    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="EXTRA_CSV_FIELDS",
                entity_key=None,
                message="Row has extra columns; skipped.",
            )
            continue
        account_id = row["account_id"].strip()
        norm_cn = usable_normalized_claim_number(row["claim_number"])
        entity_key = f"{account_id}/{norm_cn or '(blank)'}"
        if not norm_cn:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="BLANK_CLAIM_NUMBER",
                entity_key=entity_key,
                message="Activity has a blank claim_number; skipped.",
            )
            continue

        activity_type = row["type"].strip()
        if activity_type not in VALID_ACTIVITY_TYPES:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="INVALID_ACTIVITY_TYPE",
                entity_key=entity_key,
                message=f"Invalid activity type {activity_type!r}.",
            )
            continue

        try:
            activity_date = parse_date_flexible(row["activity_date"])
            if activity_date is None:
                raise ValueError("Missing activity_date")
        except ValueError as exc:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="INVALID_ACTIVITY_DATE",
                entity_key=entity_key,
                message=str(exc),
            )
            continue

        author_name = row["author"].strip()
        note = row["note"].strip()

        fp_key = (
            account_id,
            norm_cn,
            activity_date.isoformat(),
            activity_type,
            author_name,
            note,
        )
        occ_idx = occurrence_counter[fp_key]
        occurrence_counter[fp_key] += 1
        fingerprint = hashlib.sha256(
            "|".join([*fp_key, str(occ_idx)]).encode("utf-8")
        ).hexdigest()

        existing = db.scalar(
            select(Activity.id).where(Activity.source_fingerprint == fingerprint)
        )
        if existing is not None:
            summary["activities_skipped_duplicate"] += 1
            continue

        claim = db.scalar(
            select(Claim).where(
                Claim.account_id == account_id,
                Claim.normalized_claim_number == norm_cn,
            )
        )
        if claim is None:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="warning",
                code="UNMATCHED_ACTIVITY",
                entity_key=entity_key,
                message=f"No matching claim for activity on {entity_key}; skipped.",
            )
            continue

        note_lower = note.lower()
        if (activity_type == "Call" and note_lower.startswith("emailed")) or (
            activity_type == "Note" and note_lower.startswith("called")
        ) or (activity_type == "Email" and note_lower.startswith("called")):
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="info",
                code="ACTIVITY_TYPE_NOTE_MISMATCH",
                entity_key=entity_key,
                message=f"Activity type {activity_type!r} mismatches note text; preserved verbatim.",
            )

        db.add(
            Activity(
                claim_id=claim.id,
                user_id=None,
                author_name=author_name,
                activity_date=activity_date,
                type=activity_type,
                note=note,
                source="csv",
                source_fingerprint=fingerprint,
            )
        )
        summary["activities_inserted"] += 1

    db.flush()


def import_csv_inputs(
    db: Session,
    inputs: list[CsvInput],
    *,
    source: str,
    triggered_by_user_id: int | None = None,
) -> ImportBatch:
    """Import 1-4 CSV inputs in canonical dependency order within one transaction."""
    if not inputs:
        raise ImportValidationError("At least one CSV file is required")

    by_category: dict[str, CsvInput] = {}
    for item in inputs:
        if item.category in by_category:
            raise ImportValidationError(f"Duplicate CSV category provided: {item.category}")
        by_category[item.category] = item

    summary: dict[str, int] = {
        "accounts_inserted": 0,
        "accounts_updated": 0,
        "claims_inserted": 0,
        "claims_updated": 0,
        "claims_skipped_stale": 0,
        "claims_skipped_error": 0,
        "payments_matched": 0,
        "payments_unmatched": 0,
        "payments_skipped_duplicate": 0,
        "payments_reconciled": 0,
        "activities_inserted": 0,
        "activities_skipped_duplicate": 0,
    }

    batch = ImportBatch(
        triggered_by_user_id=triggered_by_user_id,
        source=source,
        status="completed",
        files_processed=[by_category[c].filename for c in IMPORT_ORDER if c in by_category],
        summary={},
        created_at=utc_now(),
    )

    try:
        db.add(batch)
        db.flush()

        touched_claim_ids: set[int] = set()
        if "accounts" in by_category:
            _import_accounts(db, batch, by_category["accounts"], summary)
        if "claims" in by_category:
            touched_claim_ids.update(_import_claims(db, batch, by_category["claims"], summary))
        if "payments" in by_category:
            touched_claim_ids.update(_import_payments(db, batch, by_category["payments"], summary))
        if "activities" in by_category:
            _import_activities(db, batch, by_category["activities"], summary)

        touched_claim_ids.update(_reconcile_unmatched_payments(db, batch, summary))

        # Recompute status-vs-cash flags on every claim touched by new claims or payments
        for claim_id in touched_claim_ids:
            claim = db.get(Claim, claim_id)
            if claim is not None:
                refresh_claim_cash_flags(db, claim)

        batch.summary = dict(summary)
        flag_modified(batch, "summary")
        record_audit_log(
            db,
            user_id=triggered_by_user_id,
            action="import.run",
            entity_type="import_batch",
            entity_id=batch.id,
            details={"source": source, "files": batch.files_processed, "summary": batch.summary},
        )
        db.commit()
        db.refresh(batch)
        return batch
    except Exception:
        db.rollback()
        raise


def import_directory(
    db: Session,
    directory: Path,
    *,
    source: str = "cli",
    triggered_by_user_id: int | None = None,
) -> ImportBatch:
    """Load CSV files from a directory and run the unified import pipeline."""
    if not directory.exists() or not directory.is_dir():
        raise ImportValidationError(f"Directory does not exist: {directory}")

    inputs: list[CsvInput] = []
    for path in sorted(directory.glob("*.csv")):
        content = path.read_bytes()
        category = classify_csv_payload(path.name, content)
        if category is not None:
            inputs.append(CsvInput(category=category, filename=path.name, content=content))

    if not inputs:
        raise ImportValidationError(f"No recognized CSV files found in {directory}")

    return import_csv_inputs(
        db,
        inputs,
        source=source,
        triggered_by_user_id=triggered_by_user_id,
    )
