"""Domain normalization, parsing, and flag calculation helpers."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib
import re

VALID_CLAIM_STATUSES = frozenset({"New", "In Review", "Appealed", "Paid", "Denied - Final"})
VALID_ACTIVITY_TYPES = frozenset({"Call", "Email", "Chat", "Note"})

# Statuses where the appeal is already filed, so the 180-day filing deadline has been met.
# "In Review" is treated as before filing: its deadline still drives urgency.
APPEAL_FILED_STATUSES = frozenset({"Appealed"})


def deadline_applies(status: str) -> bool:
    """Whether the 180-day appeal filing deadline still drives this claim's urgency."""
    return status not in APPEAL_FILED_STATUSES

# Hyphen, non-breaking hyphen, figure dash, en dash, em dash, horizontal bar, minus sign.
_DASHES = "-\u2010\u2011\u2012\u2013\u2014\u2015\u2212"
_ENUM_SEPARATORS = re.compile(f"[\\s_{re.escape(_DASHES)}]+")

# Documented synonyms (DECISIONS.md 1.12). Keys are enum_key() output.
ACTIVITY_TYPE_SYNONYMS = {
    "phone": "Call",
    "phone call": "Call",
    "e mail": "Email",
}

STRUCTURAL_FLAGS = frozenset(
    {
        "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE",
        "IMPOSSIBLE_DATE_ORDER",
        "MISSING_PAYER",
        "EXPECTED_EXCEEDS_BILLED",
        "INVALID_AMOUNT",
        "INVALID_DATE_OF_SERVICE",
        "INVALID_DENIAL_DATE",
        "INVALID_NEXT_FOLLOW_UP",
        "INVALID_CREATED_AT",
        "INVALID_CLAIM_STATUS",
        "UNKNOWN_ACCOUNT",
    }
)

# Flags that hold an imported payment out of verified cash and out of automatic
# reconciliation. Only an analyst attach (with a written reason) can match it.
PAYMENT_HOLD_FLAGS = frozenset(
    {
        "INVALID_PAYMENT_DATE",
        "MISSING_PAYMENT_REFERENCE",
        "NEGATIVE_PAYMENT",
        "ZERO_PAYMENT",
        "PAYMENT_REFERENCE_CONFLICT",
        # Looks like a corrected re-send of more than one earlier row; an analyst decides.
        "AMBIGUOUS_PAYMENT_CORRECTION",
    }
)

CASH_FLAGS = frozenset(
    {
        "PAID_WITHOUT_PAYMENT",
        "PAID_WITH_REMAINING_BALANCE",
        "FULLY_PAID_STILL_OPEN",
        "PAYMENT_ON_FINAL_DENIAL",
    }
)

APPEAL_WINDOW_DAYS = 180
SENTINEL_CUTOFF_DATE = date(2000, 1, 1)

# Largest accepted amount: $100 billion. Anything bigger is a garbage cell, and values
# beyond a signed 64-bit integer cannot even be stored in SQLite.
MAX_ABS_AMOUNT_CENTS = 10**13
_MAX_ABS_AMOUNT_DOLLARS = Decimal(MAX_ABS_AMOUNT_CENTS).scaleb(-2)

# Plain digits, or US thousands groups of exactly three (``1,234.56``, ``12,345``).
_PLAIN_AMOUNT = re.compile(r"\d+(\.\d*)?|\.\d+")
_GROUPED_AMOUNT = re.compile(r"\d{1,3}(,\d{3})+(\.\d*)?")


_EXCEL_FLOAT_INTEGER = re.compile(r"^(\d+)\.0+$")


def normalize_claim_number(raw: str) -> str:
    """Normalize claim numbers: strip/upper, and strip leading zeros if purely digits.

    Excel-style float renderings of integers (``1007.0``) collapse to ``1007``.
    """
    cleaned = raw.strip().upper()
    excel = _EXCEL_FLOAT_INTEGER.match(cleaned)
    if excel:
        cleaned = excel.group(1)
    if cleaned.isdigit():
        return cleaned.lstrip("0") or "0"
    return cleaned


def normalize_account_id(raw: str | None) -> str:
    """Canonical hospital account id: trimmed and upper-cased (`` h09 `` -> ``H09``)."""
    if raw is None:
        return ""
    return " ".join(str(raw).split()).upper()


def enum_key(raw: str | None) -> str:
    """Comparison key for enum-like cells: case, whitespace, underscore and dash insensitive."""
    if raw is None:
        return ""
    return _ENUM_SEPARATORS.sub(" ", str(raw)).strip().casefold()


_CLAIM_STATUS_BY_KEY = {enum_key(s): s for s in VALID_CLAIM_STATUSES}
_ACTIVITY_TYPE_BY_KEY = {
    **{enum_key(t): t for t in VALID_ACTIVITY_TYPES},
    **ACTIVITY_TYPE_SYNONYMS,
}


def canonical_claim_status(raw: str | None) -> str | None:
    """Map ``in review`` / ``APPEALED`` / ``Denied \u2013 Final`` to the canonical status, else None."""
    return _CLAIM_STATUS_BY_KEY.get(enum_key(raw))


def canonical_activity_type(raw: str | None) -> str | None:
    """Map ``call`` / `` EMAIL `` / ``Phone`` to the canonical activity type, else None."""
    return _ACTIVITY_TYPE_BY_KEY.get(enum_key(raw))


def usable_normalized_claim_number(raw: str | None) -> str | None:
    """Return a normalized claim key, or None when the source key is blank/unusable."""
    if raw is None or not str(raw).strip():
        return None
    normalized = normalize_claim_number(str(raw))
    if not normalized:
        return None
    return normalized


def normalize_payment_reference(raw: str) -> str:
    """Normalize payment reference: strip whitespace and uppercase."""
    return raw.strip().upper()


def payment_source_key(
    *,
    reference_normalized: str,
    account_id: str,
    normalized_claim_number: str,
    amount_cents: int,
    date_key: str,
    occurrence: int = 0,
) -> str:
    """Import identity for a remittance row.

    ``<reference>|<hash of account, claim, amount, date>``: an identical re-sent row
    yields the same key (duplicate), while a same-reference row with different content
    yields a new key (conflict). Blank references fall back to the content hash plus the
    row's occurrence index within its file, so re-importing the same file is idempotent.
    """
    content = "|".join(
        [normalize_account_id(account_id), normalized_claim_number or "", str(amount_cents), date_key]
    )
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
    if reference_normalized:
        return f"{reference_normalized}|{digest}"
    return f"NOREF|{digest}|{occurrence}"


_PAYER_SMALL_WORDS = frozenset({"of", "and", "the", "for", "de", "la", "y", "&"})


def _payer_title_case(collapsed: str) -> str:
    words = collapsed.title().split(" ")
    return " ".join(
        w.lower() if i > 0 and w.lower() in _PAYER_SMALL_WORDS else w for i, w in enumerate(words)
    )


def normalize_payer(raw: str) -> tuple[str, str, bool]:
    """Return (display_name, normalized_key, is_unknown) for a raw payer string."""
    collapsed = " ".join(raw.strip().split())
    if not collapsed:
        return ("Unknown Payer", "UNKNOWN_PAYER", True)

    normalized_key = collapsed.upper()
    words = [w for w in collapsed.split(" ") if w[:1].isalpha()]
    oddly_cased = any(
        w[0].islower() and w.lower() not in _PAYER_SMALL_WORDS for w in words
    )
    if collapsed.isupper() or collapsed.islower() or oddly_cased:
        display_name = _payer_title_case(collapsed)
    else:
        display_name = collapsed
    return (display_name, normalized_key, False)


# US-centric: slash and dash dates with the year last are month-first.
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%Y/%m/%d",
    "%m-%d-%Y",
    "%m.%d.%Y",
    "%b %d %Y",
    "%B %d %Y",
    "%d %b %Y",
    "%d %B %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%b-%d-%Y",
    "%Y%m%d",
)
_TIME_SUFFIX = re.compile(r"[T ]\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?\s*([AaPp][Mm])?\s*(Z|[+-]\d{2}:?\d{2})?$")


def parse_date_flexible(raw: str | None) -> date | None:
    """Parse common hospital-export date formats, returning None for blanks.

    Accepts ISO (``2026-12-02``, with or without a time part), US slash dates
    (``12/02/2026``, ``12/2/26``), and month names (``Dec 2, 2026``,
    ``02-Dec-2026``). Impossible dates such as ``2026-02-30`` raise ValueError.
    """
    if raw is None:
        return None
    cleaned = " ".join(raw.strip().split())
    if not cleaned:
        return None
    candidates = [cleaned]
    without_time = _TIME_SUFFIX.sub("", cleaned).strip()
    if without_time and without_time != cleaned:
        candidates.append(without_time)
    for candidate in candidates:
        compact = candidate.replace(",", " ")
        compact = " ".join(compact.split())
        for text in dict.fromkeys((candidate, compact)):
            for fmt in _DATE_FORMATS:
                try:
                    return datetime.strptime(text, fmt).date()
                except ValueError:
                    continue
    raise ValueError(f"Unrecognized date format: {raw!r}")


def parse_datetime_flexible(raw: str) -> datetime:
    """Parse ISO or common timestamps into naive UTC (offset-aware values converted first).

    Naive hospital exports are treated as UTC. Offset-bearing values such as
    `10:00+02:00` are converted to UTC before timezone info is dropped.
    """
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty timestamp")
    iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith("Z") else cleaned
    try:
        parsed = datetime.fromisoformat(iso_candidate)
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%y %H:%M",
    ):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    parsed_date = parse_date_flexible(cleaned)
    if parsed_date is None:
        raise ValueError("Empty timestamp")
    return datetime(parsed_date.year, parsed_date.month, parsed_date.day)


def parse_currency_cents(raw: str) -> int:
    """Parse USD strings into exact integer cents.

    Accepts ``$27,118.42``, ``11409.01``, ``USD 1,500``, accounting negatives
    ``($1,000.00)``, and leading or trailing minus signs (``-$50``, ``$-50``,
    ``50.00-``). Commas are accepted only as US thousands separators in groups of three;
    ``12,34`` is not a decimal comma and is rejected. Garbage, blanks, non-finite values,
    and amounts above ``MAX_ABS_AMOUNT_CENTS`` raise ValueError.
    """
    cleaned = " ".join(raw.strip().split())
    if not cleaned:
        raise ValueError("Empty currency amount")
    negative = False
    if cleaned.startswith("(") and cleaned.endswith(")"):
        negative = True
        cleaned = cleaned[1:-1].strip()
    cleaned = re.sub(r"(?i)^usd\s*|\s*usd$", "", cleaned)
    cleaned = cleaned.replace("\u2212", "-")
    if cleaned.endswith("-"):
        negative = not negative
        cleaned = cleaned[:-1].strip()
    if cleaned.startswith("-"):
        negative = not negative
        cleaned = cleaned[1:].strip()
    cleaned = cleaned.replace("$", "").replace(" ", "")
    if cleaned.startswith("-"):
        negative = not negative
        cleaned = cleaned[1:]
    # A comma is only a US thousands separator. ``12,34`` (a decimal comma) or ``1,23,456``
    # is rejected rather than silently read as a different amount.
    if _GROUPED_AMOUNT.fullmatch(cleaned):
        cleaned = cleaned.replace(",", "")
    elif not _PLAIN_AMOUNT.fullmatch(cleaned):
        raise ValueError(f"Invalid currency amount: {raw!r}")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid currency amount: {raw!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"Non-finite currency amount: {raw!r}")
    # Compare the value as written against the ceiling. Decimal comparison is exact, while
    # arithmetic rounds to the context precision, so $100,000,000,000.00000000000000001
    # must be compared before any multiplication or rounding.
    if amount > _MAX_ABS_AMOUNT_DOLLARS:
        raise ValueError(f"Currency amount out of range: {raw!r}")
    try:
        with localcontext() as ctx:
            ctx.prec = max(28, len(cleaned) + 4)
            cents = int(amount.scaleb(2).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation as exc:
        raise ValueError(f"Invalid currency amount: {raw!r}") from exc
    return -cents if negative else cents


def evaluate_denial_received_and_deadline(
    raw_denial_received: str | None,
) -> tuple[date | None, date | None, bool]:
    """Parse denial_received_date; blank, sentinel, or garbage dates keep the claim with a flag.

    A date so late that its appeal deadline is past ``date.max`` (``9999-12-31``) is a
    garbage cell too: the claim is kept with no deadline and flagged.
    """
    try:
        parsed = parse_date_flexible(raw_denial_received)
    except ValueError:
        return (None, None, True)
    if parsed is None or parsed < SENTINEL_CUTOFF_DATE:
        return (None, None, True)
    try:
        deadline = parsed + timedelta(days=APPEAL_WINDOW_DAYS)
    except OverflowError:
        return (None, None, True)
    return (parsed, deadline, False)


def compute_cash_flags(
    *,
    status: str,
    expected_amount_cents: int,
    matched_paid_cents: int,
) -> list[str]:
    """Compute status-vs-cash mismatch flags from matched payment totals.

    ``PAID_WITHOUT_PAYMENT`` means Paid with $0.00 *or less* net matched cash: an attached
    reversal can push the net below zero, which is no more paid than zero.
    """
    flags: list[str] = []
    if status == "Paid" and matched_paid_cents <= 0:
        flags.append("PAID_WITHOUT_PAYMENT")
    if status == "Paid" and matched_paid_cents > 0 and matched_paid_cents < expected_amount_cents:
        flags.append("PAID_WITH_REMAINING_BALANCE")
    if (
        status not in ("Paid", "Denied - Final")
        and expected_amount_cents > 0
        and matched_paid_cents >= expected_amount_cents
    ):
        flags.append("FULLY_PAID_STILL_OPEN")
    if status == "Denied - Final" and matched_paid_cents > 0:
        flags.append("PAYMENT_ON_FINAL_DENIAL")
    return flags


def merge_claim_flags(
    existing_flags: list[str] | None,
    *,
    structural_flags: list[str] | None = None,
    status: str,
    expected_amount_cents: int,
    matched_paid_cents: int,
) -> list[str]:
    """Combine structural import flags with recomputed cash-mismatch flags."""
    kept_structural = (
        list(structural_flags)
        if structural_flags is not None
        else [f for f in (existing_flags or []) if f in STRUCTURAL_FLAGS]
    )
    cash = compute_cash_flags(
        status=status,
        expected_amount_cents=expected_amount_cents,
        matched_paid_cents=matched_paid_cents,
    )
    ordered = list(dict.fromkeys([*kept_structural, *cash]))
    return ordered
