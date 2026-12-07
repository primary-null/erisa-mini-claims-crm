"""E.164 phone-number normalization for outbound/inbound communications."""

import re

_SEPARATORS = re.compile(r"[\s\-().]")
_DIGITS = re.compile(r"\d+")


def normalize_e164(raw: str | None) -> str | None:
    """Return ``raw`` as an E.164 string (``+<digits>``) or None if it cannot be one.

    Accepts ``+15551210001`` and common US formatting such as ``(214) 555-0123``.
    A bare 10-digit US number becomes ``+1XXXXXXXXXX``; an 11-digit number that
    starts with ``1`` gets a leading ``+``. Rejects short local numbers such as
    ``555-0199``, empty strings, and anything containing letters.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None

    has_plus = text.startswith("+")
    body = _SEPARATORS.sub("", text[1:] if has_plus else text)
    if not body or not _DIGITS.fullmatch(body):
        return None

    if has_plus:
        digits = body
    elif len(body) == 10:
        digits = "1" + body
    elif len(body) == 11 and body.startswith("1"):
        digits = body
    else:
        return None

    # E.164: country code never starts with 0; total length 8..15 digits.
    if digits[0] == "0" or not 8 <= len(digits) <= 15:
        return None
    # NANP (+1) numbers are always exactly 10 digits after the country code.
    if digits[0] == "1" and len(digits) != 11:
        return None
    return "+" + digits
