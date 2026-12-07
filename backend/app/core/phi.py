"""PHI redaction and prompt-safety sanitization utilities."""

import re

# Patterns matching PHI identifiers and sensitive personal details
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Member IDs like MBR-472823
    (re.compile(r"\bMBR-[A-Za-z0-9-]+\b", re.IGNORECASE), "[REDACTED_MEMBER_ID]"),
    # Patient refs like PT-81019
    (re.compile(r"\bPT-[A-Za-z0-9-]+\b", re.IGNORECASE), "[REDACTED_PATIENT_REF]"),
    # SSNs like 123-45-6789
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
    # Email addresses
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    # Phone numbers (US formats)
    (re.compile(r"(?<!\d)(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}(?!\d)"), "[REDACTED_PHONE]"),
    # DOB / date-of-birth labels followed by a date
    (
        re.compile(
            r"\b(?:DOB|date\s+of\s+birth|birth\s*date)\s*[:#-]?\s*(?:\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}[/-]\d{1,2}[/-]\d{1,2})",
            re.IGNORECASE,
        ),
        "DOB [REDACTED_DOB]",
    ),
]


def scrub_phi(text: str) -> str:
    """Redact PHI patterns (PT-*, MBR-*, DOB, SSN, email, phone) from free text."""
    if not text:
        return ""
    cleaned = text
    for pattern, replacement in _PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    return cleaned


def contains_phi(text: str) -> bool:
    """Return True if text appears to contain unredacted PHI markers."""
    if not text:
        return False
    for pattern, _ in _PATTERNS:
        if pattern.search(text):
            return True
    return False
