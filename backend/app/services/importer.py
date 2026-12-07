"""Idempotent CSV import service used by both CLI and API endpoints."""

from collections import Counter
import csv
from dataclasses import dataclass, field
from datetime import date, datetime
import hashlib
import io
from pathlib import Path
import re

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
    PAYMENT_HOLD_FLAGS,
    canonical_activity_type,
    canonical_claim_status,
    enum_key,
    evaluate_denial_received_and_deadline,
    merge_claim_flags,
    normalize_account_id,
    normalize_payer,
    normalize_payment_reference,
    parse_currency_cents,
    parse_date_flexible,
    parse_datetime_flexible,
    payment_source_key,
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

# A claim row whose created_at cannot be parsed is still kept, but it sorts before every
# dated version: any dated re-send supersedes it and it never overwrites a dated claim.
UNDATED_CLAIM_VERSION = datetime(1900, 1, 1)

PLACEHOLDER_HOSPITAL_PREFIX = "Unknown account"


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


def normalize_header(raw: str) -> str:
    """``Account ID`` / ``account-id`` / `` ACCOUNT_ID `` -> ``account_id``."""
    return re.sub(r"[\s\-]+", "_", raw.strip().lstrip("\ufeff").strip()).lower()


def _decode_csv(content: bytes) -> str:
    """UTF-8 (BOM optional); Excel's Windows-1252 exports fall back to cp1252/latin-1."""
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return content.decode("cp1252")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def classify_csv_headers(content: bytes) -> str | None:
    """Determine CSV category from required header names when the filename is generic."""
    text = _decode_csv(content)
    first_line = next((line for line in text.splitlines() if line.strip()), "")
    if not first_line:
        return None
    headers = {
        normalize_header(h) for h in next(csv.reader(io.StringIO(first_line))) if h and h.strip()
    }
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
    """Decode the CSV, normalize headers, skip blank lines, and validate required headers.

    Rows with more cells than headers are returned as ``None`` (malformed) unless every
    surplus cell is blank, which is just a trailing comma.
    """
    text = _decode_csv(csv_input.content)

    # Skip leading blank lines so the first non-empty line is the header.
    lines = text.splitlines(keepends=True)
    leading_blank = 0
    while lines and not lines[0].strip():
        lines.pop(0)
        leading_blank += 1
    reader = csv.DictReader(io.StringIO("".join(lines)))
    if not reader.fieldnames:
        raise ImportValidationError(f"{csv_input.filename}: missing CSV header row")

    reader.fieldnames = [normalize_header(h) if h is not None else "" for h in reader.fieldnames]
    header_set = {h for h in reader.fieldnames if h}
    required = REQUIRED_COLUMNS[csv_input.category]
    missing = sorted(required - header_set)
    if missing:
        raise ImportValidationError(
            f"{csv_input.filename}: missing required columns: {', '.join(missing)}"
        )

    rows: list[tuple[int, dict[str, str] | None]] = []
    for raw_row in reader:
        row_num = reader.line_num + leading_blank
        extra = raw_row.pop(None, None)
        if extra and any(str(cell).strip() for cell in extra):
            rows.append((row_num, None))
            continue
        cleaned_row = {
            k: (v if isinstance(v, str) else "")
            for k, v in raw_row.items()
            if k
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
    # An existing payer's display name is never renamed by import: matching is on the
    # case/whitespace-insensitive key, and the first clean spelling stays canonical.
    return payer


class _AccountResolver:
    """Resolve CSV account ids to stored account ids, case- and whitespace-insensitively."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self._cache: dict[str, str | None] = {}

    def resolve(self, raw: str | None) -> tuple[str, bool]:
        """Return (account id to store/compare, account exists)."""
        key = normalize_account_id(raw)
        if not key:
            return ("", False)
        if key not in self._cache:
            stored = key if self.db.get(Account, key) is not None else None
            if stored is None:
                stored = self.db.scalar(
                    select(Account.id).where(func.upper(func.trim(Account.id)) == key).limit(1)
                )
            self._cache[key] = stored
        stored = self._cache[key]
        return (stored or key, stored is not None)

    def remember(self, account_id: str) -> None:
        self._cache[normalize_account_id(account_id)] = account_id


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


def _cell(raw: str | None, limit: int = 40) -> str:
    """Quote a raw cell for an issue message, trimmed and capped so free text never floods it."""
    text = " ".join((raw or "").split())
    if len(text) > limit:
        text = text[: limit - 3] + "..."
    return repr(text)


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
    accounts: _AccountResolver,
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
        account_id, exists = accounts.resolve(row["account_id"])
        if not account_id:
            _add_issue(
                db,
                batch=batch,
                file_name=csv_input.filename,
                row_number=row_num,
                severity="error",
                code="BLANK_ACCOUNT_ID",
                entity_key=None,
                message="Account row has a blank account_id; skipped.",
            )
            continue
        hospital_name = " ".join(row["hospital_name"].split())
        city = " ".join(row["city"].split())
        state = " ".join(row["state"].split())

        if not exists:
            db.add(
                Account(
                    id=account_id,
                    hospital_name=hospital_name or f"{PLACEHOLDER_HOSPITAL_PREFIX} {account_id}",
                    city=city,
                    state=state,
                )
            )
            db.flush()
            accounts.remember(account_id)
            summary["accounts_inserted"] += 1
        else:
            existing = db.get(Account, account_id)
            if hospital_name:
                existing.hospital_name = hospital_name
            existing.city = city
            existing.state = state
            summary["accounts_updated"] += 1
            # A placeholder created for an unknown account is now a real account.
            for claim in db.scalars(select(Claim).where(Claim.account_id == account_id)):
                if "UNKNOWN_ACCOUNT" in (claim.data_quality_flags or []):
                    claim.data_quality_flags = [
                        f for f in claim.data_quality_flags if f != "UNKNOWN_ACCOUNT"
                    ]
    db.flush()




@dataclass
class _RowFlags:
    """Collect data-quality flags for one CSV row, logging one import issue per flag."""

    db: Session
    batch: ImportBatch
    file_name: str
    row_number: int
    entity_key: str
    flags: list[str] = field(default_factory=list)

    def flag(self, code: str, message: str, *, severity: str = "warning") -> None:
        if code not in self.flags:
            self.flags.append(code)
        _add_issue(
            self.db,
            batch=self.batch,
            file_name=self.file_name,
            row_number=self.row_number,
            severity=severity,
            code=code,
            entity_key=self.entity_key,
            message=message,
        )


def _optional_date(
    row: dict[str, str],
    column: str,
    flag_code: str,
    rf: _RowFlags,
    *,
    stored: date | None = None,
    updating: bool = False,
) -> date | None:
    """Parse a non-key date cell; garbage is flagged instead of dropping the row.

    A new claim stores NULL for a blank or garbage cell. An update keeps the stored date
    when the new cell is blank or garbage, so a later file can never erase a known date.
    """
    raw = row[column]
    try:
        parsed = parse_date_flexible(raw)
    except ValueError:
        kept = "kept the stored value" if updating else "stored as blank"
        rf.flag(flag_code, f"Unparseable {column} {_cell(raw)}; {kept} and flagged.")
        return stored if updating else None
    if parsed is None and updating:
        return stored
    return parsed


def _optional_amount(row: dict[str, str], column: str, rf: _RowFlags) -> int | None:
    """Parse a claim amount cell; garbage returns None plus an INVALID_AMOUNT flag."""
    raw = row[column]
    try:
        return parse_currency_cents(raw)
    except ValueError:
        rf.flag("INVALID_AMOUNT", f"Unparseable or out-of-range {column} {_cell(raw)}; flagged for review.")
        return None


_CLAIM_SOURCE_FIELDS = (
    "raw_claim_number",
    "patient_ref",
    "payer_id",
    "date_of_service",
    "billed_amount_cents",
    "expected_amount_cents",
    "denial_date",
    "denial_received_date",
    "appeal_deadline",
    "denial_reason",
    "next_follow_up",
    "source_created_at",
    "status",
)


def _claim_snapshot(claim: Claim) -> tuple:
    return tuple(getattr(claim, name) for name in _CLAIM_SOURCE_FIELDS)


def _is_placeholder_account(account: Account | None) -> bool:
    return account is not None and account.hospital_name == (
        f"{PLACEHOLDER_HOSPITAL_PREFIX} {account.id}"
    )


def _import_claims(
    db: Session,
    batch: ImportBatch,
    csv_input: CsvInput,
    summary: dict[str, int],
    accounts: _AccountResolver,
) -> set[int]:
    touched_claim_ids: set[int] = set()
    # Claims whose status this file set. Denied - Final locks a claim only when it was final
    # before this file: within one file the newest version wins whatever the row order.
    status_set_by_file: set[int] = set()
    file_name = csv_input.filename

    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="error",
                code="EXTRA_CSV_FIELDS",
                entity_key=None,
                message="Row has more cells than the header (unquoted comma?); skipped.",
            )
            summary["claims_skipped_error"] += 1
            continue

        # --- Identity: the only reason a claim row may be rejected.
        account_id, account_known = accounts.resolve(row["account_id"])
        raw_cn = row["claim_number"]
        norm_cn = usable_normalized_claim_number(raw_cn)
        entity_key = f"{account_id or '(blank)'}/{norm_cn or '(blank)'}"
        if not account_id or not norm_cn:
            missing = "account_id" if not account_id else "claim_number"
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="error",
                code="BLANK_ACCOUNT_ID" if not account_id else "BLANK_CLAIM_NUMBER",
                entity_key=entity_key,
                message=f"Blank {missing} cannot be used as a composite key; claim skipped.",
            )
            summary["claims_skipped_error"] += 1
            continue

        existing = (
            db.scalar(
                select(Claim).where(
                    Claim.account_id == account_id,
                    Claim.normalized_claim_number == norm_cn,
                )
            )
            if account_known
            else None
        )

        # --- Version ordering first, so stale rows log no field-level noise.
        try:
            source_created_at: datetime | None = parse_datetime_flexible(row["created_at"])
        except ValueError:
            source_created_at = None
        if existing is not None:
            if source_created_at is None:
                _add_issue(
                    db,
                    batch=batch,
                    file_name=file_name,
                    row_number=row_num,
                    severity="warning",
                    code="UNDATED_CLAIM_VERSION_SKIPPED",
                    entity_key=entity_key,
                    message=(
                        f"Unparseable created_at {_cell(row['created_at'])} cannot be ordered "
                        "against the stored version; existing claim kept unchanged."
                    ),
                )
                summary["claims_skipped_stale"] += 1
                continue
            if source_created_at < existing.source_created_at:
                _add_issue(
                    db,
                    batch=batch,
                    file_name=file_name,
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

        rf = _RowFlags(db, batch, file_name, row_num, entity_key)

        if not account_known:
            db.add(
                Account(
                    id=account_id,
                    hospital_name=f"{PLACEHOLDER_HOSPITAL_PREFIX} {account_id}",
                    city="",
                    state="",
                )
            )
            db.flush()
            accounts.remember(account_id)
        if not account_known or _is_placeholder_account(db.get(Account, account_id)):
            rf.flag(
                "UNKNOWN_ACCOUNT",
                f"Account {account_id!r} is not in any imported accounts file; claim kept under a "
                "placeholder account until the account row arrives.",
            )

        if source_created_at is None:
            rf.flag(
                "INVALID_CREATED_AT",
                f"Unparseable created_at {_cell(row['created_at'])}; claim kept and ordered "
                "before any dated version.",
            )
            source_created_at = UNDATED_CLAIM_VERSION

        # --- Non-key fields: bad cells are flagged. A new claim stores NULL; an update keeps
        # the stored value, so a blank or garbage cell in a later file never erases a date.
        updating = existing is not None
        dos = _optional_date(
            row,
            "date_of_service",
            "INVALID_DATE_OF_SERVICE",
            rf,
            stored=existing.date_of_service if updating else None,
            updating=updating,
        )
        denial_date = _optional_date(
            row,
            "denial_date",
            "INVALID_DENIAL_DATE",
            rf,
            stored=existing.denial_date if updating else None,
            updating=updating,
        )
        next_follow_up = _optional_date(
            row,
            "next_follow_up",
            "INVALID_NEXT_FOLLOW_UP",
            rf,
            stored=existing.next_follow_up if updating else None,
            updating=updating,
        )
        raw_drd = row["denial_received_date"]
        denial_received_date, appeal_deadline, invalid_drd = evaluate_denial_received_and_deadline(
            raw_drd
        )
        if invalid_drd and updating and existing.denial_received_date is not None:
            # Keep the stored date and recompute the deadline from it. A blank cell is not
            # flagged; a garbage or sentinel cell is.
            denial_received_date, appeal_deadline, _ = evaluate_denial_received_and_deadline(
                existing.denial_received_date.isoformat()
            )
            if raw_drd.strip():
                rf.flag(
                    "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE",
                    f"Unparseable, sentinel, or out-of-range denial_received_date ({_cell(raw_drd)}); "
                    "kept the stored value and flagged.",
                )
        elif invalid_drd:
            rf.flag(
                "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE",
                f"Blank, sentinel, unparseable, or out-of-range denial_received_date ({_cell(raw_drd)}); "
                "appeal_deadline set to NULL.",
            )
        billed_cents = _optional_amount(row, "billed_amount", rf)
        expected_cents = _optional_amount(row, "expected_amount", rf)

        raw_status = row["status"]
        incoming_status = canonical_claim_status(raw_status)
        if incoming_status is None:
            kept = "its current status" if existing is not None else "status New"
            rf.flag(
                "INVALID_CLAIM_STATUS",
                f"Unknown claim status {_cell(raw_status)}; claim kept with {kept}.",
            )

        # Like a date, a blank payer on a newer version keeps the stored payer instead of
        # moving the claim (and its recovered cash) to Unknown Payer.
        stored_payer = db.get(Payer, existing.payer_id) if updating else None
        if (
            stored_payer is not None
            and not stored_payer.is_unknown
            and normalize_payer(row["payer_name"])[2]
        ):
            payer = stored_payer
        else:
            payer = _get_or_create_payer(db, row["payer_name"])
            if payer.is_unknown:
                rf.flag("MISSING_PAYER", "Blank payer_name normalized to Unknown Payer.")

        if (denial_date and dos and denial_date < dos) or (
            denial_received_date and denial_date and denial_received_date < denial_date
        ):
            rf.flag(
                "IMPOSSIBLE_DATE_ORDER",
                "Chronological date anomaly (denial_date < date_of_service or "
                "denial_received_date < denial_date); claim ingested.",
            )

        if billed_cents is not None and expected_cents is not None and expected_cents > billed_cents:
            rf.flag("EXPECTED_EXCEEDS_BILLED", "expected_amount exceeds billed_amount.")
        if (billed_cents is not None and billed_cents <= 0) or (
            expected_cents is not None and expected_cents < 0
        ):
            rf.flag("INVALID_AMOUNT", "Non-positive billed_amount or negative expected_amount.")

        if existing is None:
            status = incoming_status or "New"
            expected_value = expected_cents if expected_cents is not None else 0
            claim = Claim(
                account_id=account_id,
                raw_claim_number=raw_cn.strip(),
                normalized_claim_number=norm_cn,
                patient_ref=row["patient_ref"].strip(),
                payer_id=payer.id,
                date_of_service=dos,
                billed_amount_cents=billed_cents if billed_cents is not None else 0,
                expected_amount_cents=expected_value,
                denial_date=denial_date,
                denial_received_date=denial_received_date,
                appeal_deadline=appeal_deadline,
                denial_reason=row["denial_reason"].strip(),
                status=status,
                next_follow_up=next_follow_up,
                source_created_at=source_created_at,
                data_quality_flags=merge_claim_flags(
                    [],
                    structural_flags=rf.flags,
                    status=status,
                    expected_amount_cents=expected_value,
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
                    new_status=status,
                    reason="Initial CSV import",
                    source="import",
                    changed_at=utc_now(),
                )
            )
            touched_claim_ids.add(claim.id)
            status_set_by_file.add(claim.id)
            summary["claims_inserted"] += 1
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
        before = _claim_snapshot(existing)

        existing.raw_claim_number = raw_cn.strip()
        existing.patient_ref = row["patient_ref"].strip() or existing.patient_ref
        existing.payer_id = payer.id
        existing.date_of_service = dos
        if billed_cents is not None:
            existing.billed_amount_cents = billed_cents
        if expected_cents is not None:
            existing.expected_amount_cents = expected_cents
        existing.denial_date = denial_date
        existing.denial_received_date = denial_received_date
        existing.appeal_deadline = appeal_deadline
        existing.denial_reason = row["denial_reason"].strip() or existing.denial_reason
        existing.next_follow_up = next_follow_up
        existing.source_created_at = source_created_at

        if incoming_status is None or incoming_status == existing.status:
            pass
        elif has_manual_override:
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="info",
                code="STATUS_CONFLICT_PRESERVED_ANALYST_STATUS",
                entity_key=entity_key,
                message=(
                    f"Preserved analyst status {existing.status!r} instead of CSV status "
                    f"{incoming_status!r}."
                ),
            )
        elif existing.status == "Denied - Final" and existing.id not in status_set_by_file:
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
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
            status_set_by_file.add(existing.id)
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
            structural_flags=rf.flags,
            status=existing.status,
            expected_amount_cents=existing.expected_amount_cents,
            matched_paid_cents=paid_cents,
        )
        # The optimistic-concurrency version moves only when the claim actually changed, so
        # an identical weekly re-send never 409s an analyst who is mid-edit.
        if _claim_snapshot(existing) != before:
            existing.version = int(existing.version or 0) + 1
            summary["claims_changed"] += 1
        touched_claim_ids.add(existing.id)
        summary["claims_updated"] += 1

    db.flush()
    return touched_claim_ids


_PAYMENT_HOLD_MESSAGES = {
    "INVALID_PAYMENT_DATE": (
        "Unparseable payment_date {raw_date}; payment held unmatched with the import date "
        "as a placeholder until an analyst reviews it. A re-send of this row with a "
        "readable date updates it in place."
    ),
    "MISSING_PAYMENT_REFERENCE": (
        "Blank payment reference; payment held unmatched (no reference to deduplicate on) "
        "until an analyst reviews it. A later row with the reference filled in is held "
        "for review rather than counted again."
    ),
    "NEGATIVE_PAYMENT": (
        "Negative amount (reversal or recoupment); held unmatched and excluded from verified "
        "cash until an analyst attaches it."
    ),
    "ZERO_PAYMENT": "$0.00 payment held unmatched and excluded from verified cash.",
}


# A clean row that could be a corrected re-send of more than one earlier held row is
# itself held with this flag; an analyst decides (see _correction_candidates).
AMBIGUOUS_CORRECTION_FLAG = "AMBIGUOUS_PAYMENT_CORRECTION"


def _stored_date_was_placeholder(payment: Payment) -> bool:
    """True when the stored payment_date is not a date the file sent.

    Either the row is still held for an unreadable date, or an analyst attached it and
    typed the real date in. In both cases its import identity still carries the raw
    unreadable cell, so it no longer matches the identity of its stored fields.
    """
    if "INVALID_PAYMENT_DATE" in (payment.data_quality_flags or []):
        return True
    if not payment.source_key or not payment.reference_normalized:
        return False
    return payment.source_key != payment_source_key(
        reference_normalized=payment.reference_normalized,
        account_id=payment.account_id,
        normalized_claim_number=payment.normalized_claim_number,
        amount_cents=payment.amount_cents,
        date_key=payment.payment_date.isoformat(),
    )


def _correction_candidates(
    db: Session,
    batch: ImportBatch,
    *,
    account_id: str,
    norm_cn: str,
    norm_ref: str,
    amount_cents: int,
    payment_date: date | None,
) -> list[tuple[Payment, str]]:
    """Earlier held (or held, then attached) rows this clean row could be a correction of.

    A correction fills in exactly what the hold flag said was missing, and nothing else
    differs:

    - ``MISSING_PAYMENT_REFERENCE``: same account, claim, amount and date; the earlier
      row's reference is blank and this row has one.
    - ``INVALID_PAYMENT_DATE``: same account, claim, amount and reference; the earlier
      row's date was unreadable and this row's date is real.

    Only the date case is applied automatically (the shared reference links the rows).
    A blank-reference match holds the new row for an analyst instead, because the same
    account, claim, amount, and date can also be a genuinely separate remittance.

    Rows from this same file, rows dismissed as duplicates, and rows held for a
    reference conflict are never candidates. Returns (payment, flag cured) pairs.
    """
    if not norm_ref or payment_date is None:
        return []
    account_key = normalize_account_id(account_id)
    base = select(Payment).where(
        Payment.normalized_claim_number == norm_cn,
        Payment.amount_cents == amount_cents,
        Payment.dismissed_at.is_(None),
        or_(Payment.import_batch_id.is_(None), Payment.import_batch_id != batch.id),
    ).execution_options(populate_existing=True)  # attach state may have changed since load
    found: list[tuple[Payment, str]] = []
    for payment in db.scalars(
        base.where(Payment.reference_normalized == "", Payment.payment_date == payment_date)
        .order_by(Payment.id)
    ):
        flags = payment.data_quality_flags or []
        if (
            normalize_account_id(payment.account_id) == account_key
            and "MISSING_PAYMENT_REFERENCE" in flags
            and "INVALID_PAYMENT_DATE" not in flags
        ):
            found.append((payment, "MISSING_PAYMENT_REFERENCE"))
    for payment in db.scalars(
        base.where(Payment.reference_normalized == norm_ref).order_by(Payment.id)
    ):
        if (
            normalize_account_id(payment.account_id) == account_key
            # A conflict hold is resolved by an analyst, never by a later import.
            and "PAYMENT_REFERENCE_CONFLICT" not in (payment.data_quality_flags or [])
            and _stored_date_was_placeholder(payment)
        ):
            found.append((payment, "INVALID_PAYMENT_DATE"))
    return found


def _apply_payment_correction(
    db: Session,
    batch: ImportBatch,
    payment: Payment,
    cured_flag: str,
    *,
    raw_ref: str,
    norm_ref: str,
    payment_date: date,
    source_key: str,
    file_name: str,
    row_num: int,
    entity_key: str,
) -> None:
    """Fill in the cured field on the original row, keeping its matched/attached state."""
    previous_key = payment.source_key
    details: dict = {
        "payment_id": payment.id,
        "import_batch_id": batch.id,
        "cured_flag": cured_flag,
        "account_id": payment.account_id,
        "normalized_claim_number": payment.normalized_claim_number,
        "amount_cents": payment.amount_cents,
        "attached_claim_id": payment.claim_id,
        "previous_source_key": previous_key,
        "source_key": source_key,
    }
    if cured_flag == "MISSING_PAYMENT_REFERENCE":
        payment.reference_raw = raw_ref
        payment.reference_normalized = norm_ref
        details["reference_normalized"] = norm_ref
        change = f"reference filled in as {norm_ref}"
    else:
        previous_date = payment.payment_date
        payment.payment_date = payment_date
        details["reference_normalized"] = norm_ref
        details["previous_payment_date"] = previous_date.isoformat()
        details["payment_date"] = payment_date.isoformat()
        change = f"payment_date set to {payment_date.isoformat()}"
        if previous_date != payment_date:
            change += f" (was {previous_date.isoformat()})"
    payment.source_key = source_key
    if previous_key and payment.superseded_source_key is None:
        payment.superseded_source_key = previous_key
    payment.data_quality_flags = [
        f for f in (payment.data_quality_flags or []) if f != cured_flag
    ]
    flag_modified(payment, "data_quality_flags")
    db.flush()

    state = (
        "it stays attached to its claim, so the cash is counted once"
        if payment.claim_id is not None and not payment.is_unmatched
        else "it is still unmatched"
    )
    _add_issue(
        db,
        batch=batch,
        file_name=file_name,
        row_number=row_num,
        severity="info",
        code="PAYMENT_CORRECTED_BY_RESEND",
        entity_key=entity_key,
        message=(
            f"Re-sent row corrects earlier payment #{payment.id} ({cured_flag} cleared, "
            f"{change}); no new payment was created and {state}."
        ),
    )
    record_audit_log(
        db,
        user_id=batch.triggered_by_user_id,
        action="payment.corrected_by_resend",
        entity_type="payment",
        entity_id=payment.id,
        details=details,
    )


def _import_payments(
    db: Session,
    batch: ImportBatch,
    csv_input: CsvInput,
    summary: dict[str, int],
    accounts: _AccountResolver,
) -> set[int]:
    touched_claim_ids: set[int] = set()
    file_name = csv_input.filename
    placeholder_date = (batch.created_at or utc_now()).date()
    no_reference_seen: Counter[str] = Counter()

    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="error",
                code="EXTRA_CSV_FIELDS",
                entity_key=None,
                message="Row has more cells than the header (unquoted comma?); skipped.",
            )
            summary["payments_rejected"] += 1
            continue
        account_id, _ = accounts.resolve(row["account_id"])
        raw_cn = row["claim_number"]
        usable_cn = usable_normalized_claim_number(raw_cn)
        norm_cn = usable_cn or ""
        raw_ref = " ".join(row["reference"].split())
        norm_ref = normalize_payment_reference(raw_ref)
        entity_key = f"{account_id or '(blank)'}/{norm_cn or '(blank)'}/{norm_ref or '(blank)'}"

        try:
            amount_cents = parse_currency_cents(row["amount"])
        except ValueError:
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="error",
                code="INVALID_PAYMENT_AMOUNT",
                entity_key=entity_key,
                message=(
                    f"Unparseable or out-of-range payment amount {_cell(row['amount'])}; no cash value can be "
                    "recorded, so the row was rejected. Correct and re-send it."
                ),
            )
            summary["payments_rejected"] += 1
            continue

        hold_flags: list[str] = []
        raw_date = " ".join(row["payment_date"].split())
        try:
            payment_date = parse_date_flexible(raw_date)
        except ValueError:
            payment_date = None
        if payment_date is None:
            hold_flags.append("INVALID_PAYMENT_DATE")
            date_key = f"raw:{raw_date.upper()}"
        else:
            date_key = payment_date.isoformat()
        if not norm_ref:
            hold_flags.append("MISSING_PAYMENT_REFERENCE")
        if amount_cents < 0:
            hold_flags.append("NEGATIVE_PAYMENT")
        elif amount_cents == 0:
            hold_flags.append("ZERO_PAYMENT")

        key_args = {
            "reference_normalized": norm_ref,
            "account_id": account_id,
            "normalized_claim_number": norm_cn,
            "amount_cents": amount_cents,
            "date_key": date_key,
        }
        if norm_ref:
            source_key = payment_source_key(**key_args)
        else:
            content_key = payment_source_key(**key_args)
            occurrence = no_reference_seen[content_key]
            no_reference_seen[content_key] += 1
            source_key = payment_source_key(**key_args, occurrence=occurrence)

        # A replay of a row that a later file already corrected carries the identity the
        # correction replaced, so it is a duplicate too.
        if (
            db.scalar(
                select(Payment.id).where(
                    or_(
                        Payment.source_key == source_key,
                        Payment.superseded_source_key == source_key,
                    )
                )
            )
            is not None
        ):
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="warning",
                code="DUPLICATE_PAYMENT_REFERENCE",
                entity_key=norm_ref or entity_key,
                message=(
                    f"Identical re-sent payment {norm_ref or '(blank reference)'} "
                    "(same account, claim, amount, and date) ignored."
                ),
            )
            summary["payments_skipped_duplicate"] += 1
            continue

        # A re-send that fills in what an earlier held row was missing updates that row.
        ambiguous_message = None
        candidates = _correction_candidates(
            db,
            batch,
            account_id=account_id,
            norm_cn=norm_cn,
            norm_ref=norm_ref,
            amount_cents=amount_cents,
            payment_date=payment_date,
        )
        # Only a date fix is applied automatically: the shared reference ties the two rows
        # together. A blank-reference match (same account, claim, amount, and date) cannot
        # tell a corrected re-send from a separate remittance, so an analyst decides.
        if len(candidates) == 1 and candidates[0][1] == "INVALID_PAYMENT_DATE":
            original, cured_flag = candidates[0]
            _apply_payment_correction(
                db,
                batch,
                original,
                cured_flag,
                raw_ref=raw_ref,
                norm_ref=norm_ref,
                payment_date=payment_date,
                source_key=source_key,
                file_name=file_name,
                row_num=row_num,
                entity_key=entity_key,
            )
            summary["payments_corrected"] += 1
            if original.claim_id is not None and not original.is_unmatched:
                touched_claim_ids.add(original.claim_id)
            continue
        if candidates:
            hold_flags.append(AMBIGUOUS_CORRECTION_FLAG)
            ids = ", ".join(f"#{p.id}" for p, _ in candidates)
            ambiguous_message = (
                f"This row may be a corrected re-send of earlier payment {ids} (same account, "
                "claim, and amount). Nothing was changed and this row is held unmatched so the "
                "cash is not counted twice. If it repeats an earlier payment, dismiss it as a "
                "confirmed duplicate; if it is a separate payment, attach it."
            )

        conflict_message = None
        if norm_ref:
            prior = db.scalar(
                select(Payment)
                .where(Payment.reference_normalized == norm_ref)
                .order_by(Payment.id)
                .limit(1)
            )
            if prior is not None:
                comparisons = (
                    (
                        "account",
                        normalize_account_id(prior.account_id) == normalize_account_id(account_id),
                    ),
                    ("claim", prior.normalized_claim_number == norm_cn),
                    ("amount", prior.amount_cents == amount_cents),
                    ("date", payment_date is not None and prior.payment_date == payment_date),
                )
                differs = [label for label, same in comparisons if not same]
                hold_flags.append("PAYMENT_REFERENCE_CONFLICT")
                conflict_message = (
                    f"Reference {norm_ref} was already imported with a different "
                    f"{', '.join(differs) or 'content'}; this row is held unmatched for review "
                    "and the first payment is unchanged. If it repeats the first payment, "
                    "dismiss it as a confirmed duplicate. If it is a separate payment, dismiss "
                    "this row and have the payer re-send it under its own reference; "
                    "re-sending the same reference does not clear this hold."
                )
                if AMBIGUOUS_CORRECTION_FLAG in hold_flags:
                    # A conflict row cannot be attached, so the "attach it if separate"
                    # advice would be wrong. Fold the possible duplicate into this message.
                    hold_flags.remove(AMBIGUOUS_CORRECTION_FLAG)
                    ids = ", ".join(f"#{p.id}" for p, _ in candidates)
                    conflict_message += (
                        f" It may also repeat earlier payment {ids}, which has the same "
                        "account, claim, and amount."
                    )

        claim = None
        if not usable_cn:
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="error",
                code="BLANK_CLAIM_NUMBER",
                entity_key=entity_key,
                message=(
                    "Payment has a blank claim_number; quarantined unmatched and excluded "
                    "from automatic reconciliation."
                ),
            )
        elif not hold_flags and account_id:
            claim = db.scalar(
                select(Claim).where(
                    Claim.account_id == account_id,
                    Claim.normalized_claim_number == usable_cn,
                )
            )

        is_unmatched = claim is None
        payment = Payment(
            claim_id=claim.id if claim else None,
            account_id=account_id,
            raw_claim_number=raw_cn.strip(),
            normalized_claim_number=norm_cn,
            payment_date=payment_date or placeholder_date,
            amount_cents=amount_cents,
            reference_raw=raw_ref,
            reference_normalized=norm_ref,
            source_key=source_key,
            data_quality_flags=hold_flags,
            is_unmatched=is_unmatched,
            import_batch_id=batch.id,
        )
        db.add(payment)
        db.flush()

        for flag in hold_flags:
            if flag == "PAYMENT_REFERENCE_CONFLICT":
                message = conflict_message
            elif flag == AMBIGUOUS_CORRECTION_FLAG:
                message = ambiguous_message
            else:
                message = _PAYMENT_HOLD_MESSAGES[flag].format(raw_date=_cell(raw_date))
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="warning",
                code=flag,
                entity_key=entity_key,
                message=message,
            )
        if hold_flags:
            summary["payments_held"] += 1
        if "PAYMENT_REFERENCE_CONFLICT" in hold_flags:
            summary["payments_conflicts"] += 1

        if is_unmatched:
            summary["payments_unmatched"] += 1
            if not hold_flags:
                _add_issue(
                    db,
                    batch=batch,
                    file_name=file_name,
                    row_number=row_num,
                    severity="warning",
                    code="UNMATCHED_PAYMENT",
                    entity_key=entity_key,
                    message=(
                        f"Orphan payment {norm_ref} quarantined "
                        f"(no matching claim {account_id}/{norm_cn})."
                    ),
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
    """Auto-link quarantined or detached payments if matching claims now exist.

    Payments held with an import hold flag (bad date, blank reference, negative or zero
    amount, reference conflict) are never auto-linked; an analyst attaches them.
    """
    touched_claim_ids: set[int] = set()
    unmatched_payments = db.scalars(
        select(Payment).where(
            or_(Payment.is_unmatched.is_(True), Payment.claim_id.is_(None)),
            Payment.dismissed_at.is_(None),
        )
    ).all()

    for payment in unmatched_payments:
        if not payment.normalized_claim_number:
            continue
        if set(payment.data_quality_flags or []) & PAYMENT_HOLD_FLAGS:
            continue
        claim = db.scalar(
            select(Claim).where(
                func.upper(Claim.account_id) == normalize_account_id(payment.account_id),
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
    accounts: _AccountResolver,
) -> None:
    occurrence_counter: Counter[tuple[str, str, str, str, str, str]] = Counter()
    file_name = csv_input.filename

    def reject(row_num: int, code: str, entity_key: str | None, message: str) -> None:
        _add_issue(
            db,
            batch=batch,
            file_name=file_name,
            row_number=row_num,
            severity="error",
            code=code,
            entity_key=entity_key,
            message=message,
        )
        summary["activities_skipped_error"] += 1

    for row_num, row in _parse_csv_rows(csv_input):
        if row is None:
            reject(
                row_num,
                "EXTRA_CSV_FIELDS",
                None,
                "Row has more cells than the header (unquoted comma?); skipped.",
            )
            continue
        account_id, _ = accounts.resolve(row["account_id"])
        norm_cn = usable_normalized_claim_number(row["claim_number"])
        entity_key = f"{account_id or '(blank)'}/{norm_cn or '(blank)'}"
        if not account_id or not norm_cn:
            missing = "account_id" if not account_id else "claim_number"
            reject(
                row_num,
                "BLANK_ACCOUNT_ID" if not account_id else "BLANK_CLAIM_NUMBER",
                entity_key,
                f"Activity has a blank {missing}; skipped.",
            )
            continue

        raw_type = row["type"]
        activity_type = canonical_activity_type(raw_type)
        if activity_type is None:
            reject(
                row_num,
                "INVALID_ACTIVITY_TYPE",
                entity_key,
                f"Unknown activity type {_cell(raw_type)} (expected Call, Email, Chat, or "
                "Note); activity skipped.",
            )
            continue

        try:
            activity_date = parse_date_flexible(row["activity_date"])
            if activity_date is None:
                raise ValueError("Missing activity_date")
        except ValueError:
            reject(
                row_num,
                "INVALID_ACTIVITY_DATE",
                entity_key,
                f"Missing or unparseable activity_date {_cell(row['activity_date'])}; "
                "activity skipped.",
            )
            continue

        author_name = " ".join(row["author"].split())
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
                file_name=file_name,
                row_number=row_num,
                severity="warning",
                code="UNMATCHED_ACTIVITY",
                entity_key=entity_key,
                message=f"No matching claim for activity on {entity_key}; skipped.",
            )
            summary["activities_skipped_error"] += 1
            continue

        if enum_key(raw_type) != enum_key(activity_type):
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
                row_number=row_num,
                severity="info",
                code="ACTIVITY_TYPE_NORMALIZED",
                entity_key=entity_key,
                message=f"Activity type {_cell(raw_type)} mapped to {activity_type!r}.",
            )

        note_lower = note.lower()
        if (activity_type == "Call" and note_lower.startswith("emailed")) or (
            activity_type == "Note" and note_lower.startswith("called")
        ) or (activity_type == "Email" and note_lower.startswith("called")):
            _add_issue(
                db,
                batch=batch,
                file_name=file_name,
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
        "claims_changed": 0,
        "claims_skipped_stale": 0,
        "claims_skipped_error": 0,
        "payments_matched": 0,
        "payments_unmatched": 0,
        "payments_held": 0,
        "payments_conflicts": 0,
        "payments_skipped_duplicate": 0,
        "payments_rejected": 0,
        "payments_reconciled": 0,
        "payments_corrected": 0,
        "activities_inserted": 0,
        "activities_skipped_duplicate": 0,
        "activities_skipped_error": 0,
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

        accounts = _AccountResolver(db)
        touched_claim_ids: set[int] = set()
        if "accounts" in by_category:
            _import_accounts(db, batch, by_category["accounts"], summary, accounts)
        if "claims" in by_category:
            touched_claim_ids.update(
                _import_claims(db, batch, by_category["claims"], summary, accounts)
            )
        if "payments" in by_category:
            touched_claim_ids.update(
                _import_payments(db, batch, by_category["payments"], summary, accounts)
            )
        if "activities" in by_category:
            _import_activities(db, batch, by_category["activities"], summary, accounts)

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
    """Load CSV files from a directory and run the unified import pipeline.

    Error messages never include the server-side path.
    """
    if not directory.exists() or not directory.is_dir():
        raise ImportValidationError("Import directory does not exist.")

    inputs: list[CsvInput] = []
    for path in sorted(directory.glob("*.csv")):
        content = path.read_bytes()
        category = classify_csv_payload(path.name, content)
        if category is not None:
            inputs.append(CsvInput(category=category, filename=path.name, content=content))

    if not inputs:
        raise ImportValidationError(
            "No recognized CSV files (accounts, claims, payments, activities) found in the "
            "import directory."
        )

    return import_csv_inputs(
        db,
        inputs,
        source=source,
        triggered_by_user_id=triggered_by_user_id,
    )
