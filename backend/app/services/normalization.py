"""Domain normalization, parsing, and flag calculation helpers."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

VALID_CLAIM_STATUSES = frozenset({"New", "In Review", "Appealed", "Paid", "Denied - Final"})
VALID_ACTIVITY_TYPES = frozenset({"Call", "Email", "Chat", "Note"})

STRUCTURAL_FLAGS = frozenset(
    {
        "MISSING_OR_INVALID_DENIAL_RECEIVED_DATE",
        "IMPOSSIBLE_DATE_ORDER",
        "MISSING_PAYER",
        "EXPECTED_EXCEEDS_BILLED",
        "INVALID_AMOUNT",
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


def normalize_claim_number(raw: str) -> str:
    """Normalize claim numbers: strip/upper, and strip leading zeros if purely digits."""
    cleaned = raw.strip().upper()
    if cleaned.isdigit():
        return cleaned.lstrip("0") or "0"
    return cleaned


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


def normalize_payer(raw: str) -> tuple[str, str, bool]:
    """Return (display_name, normalized_key, is_unknown) for a raw payer string."""
    collapsed = " ".join(raw.strip().split())
    if not collapsed:
        return ("Unknown Payer", "UNKNOWN_PAYER", True)

    normalized_key = collapsed.upper()
    if collapsed.isupper() or collapsed.islower():
        display_name = collapsed.title()
    else:
        display_name = collapsed
    return (display_name, normalized_key, False)


def parse_date_flexible(raw: str | None) -> date | None:
    """Parse YYYY-MM-DD or MM/DD/YYYY dates, returning None for blanks."""
    if raw is None:
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).date()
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
        "%Y-%m-%d",
        "%m/%d/%Y",
    ):
        try:
            return datetime.strptime(cleaned, fmt)
        except ValueError:
            continue
    raise ValueError(f"Unrecognized datetime format: {raw!r}")


def parse_currency_cents(raw: str) -> int:
    """Parse USD string like '$27,118.42' or '11409.01' into exact integer cents."""
    cleaned = raw.strip().replace("$", "").replace(",", "").strip()
    if not cleaned:
        raise ValueError("Empty currency amount")
    try:
        amount = Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid currency amount: {raw!r}") from exc
    if not amount.is_finite():
        raise ValueError(f"Non-finite currency amount: {raw!r}")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def evaluate_denial_received_and_deadline(
    raw_denial_received: str | None,
) -> tuple[date | None, date | None, bool]:
    """Parse denial_received_date; blank, sentinel, or garbage dates keep the claim with a flag."""
    try:
        parsed = parse_date_flexible(raw_denial_received)
    except ValueError:
        return (None, None, True)
    if parsed is None or parsed < SENTINEL_CUTOFF_DATE:
        return (None, None, True)
    return (parsed, parsed + timedelta(days=APPEAL_WINDOW_DAYS), False)


def compute_cash_flags(
    *,
    status: str,
    expected_amount_cents: int,
    matched_paid_cents: int,
) -> list[str]:
    """Compute status-vs-cash mismatch flags from matched payment totals."""
    flags: list[str] = []
    if status == "Paid" and matched_paid_cents == 0:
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
