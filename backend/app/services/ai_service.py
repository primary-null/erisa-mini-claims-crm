"""Read-only AI summary & narrative service with PHI scrubbing and injection isolation."""

import json
import re

import httpx

from app.core.clock import utc_now
from app.core.config import Settings
from app.core.phi import scrub_phi
from app.schemas.ai import ClaimAiSummaryOut, DashboardAiNarrativeOut
from app.schemas.claim import ClaimDetailOut
from app.schemas.dashboard import DashboardRecoveryOut

_USD_IN_TEXT = re.compile(r"\$[\d,]+(?:\.\d{2})?")
_PAID_AS_STATUS = re.compile(r"\bPaid\b")


class LlmUnavailableError(RuntimeError):
    """Raised when LLM is unconfigured or unreachable (HTTP 503)."""


class LlmBadGatewayError(RuntimeError):
    """Raised when LLM returns an upstream error or invalid payload (HTTP 502)."""


def _format_usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _deadline_bucket(days_until: int | None) -> str:
    if days_until is None:
        return "missing_or_invalid_denial_received_date"
    if days_until < 0:
        return "expired"
    if days_until <= 30:
        return "urgent_0_to_30_days"
    return "standard_over_30_days"


def _allowlisted_claim_facts(detail: ClaimDetailOut) -> dict:
    type_counts: dict[str, int] = {}
    for act in detail.activities:
        type_counts[act.type] = type_counts.get(act.type, 0) + 1
    return {
        "hospital_name": detail.account.hospital_name,
        "payer_name": detail.payer.name if detail.payer else "Unknown Payer",
        "verified_status": detail.status,
        "billed_amount_usd": _format_usd(detail.billed_amount_cents),
        "expected_amount_usd": _format_usd(detail.expected_amount_cents),
        "verified_paid_amount_usd": _format_usd(detail.paid_amount_cents),
        "remaining_owed_usd": _format_usd(detail.remaining_owed_cents),
        "days_until_deadline": detail.days_until_deadline,
        "deadline_bucket": _deadline_bucket(detail.days_until_deadline),
        "data_quality_flags": detail.data_quality_flags,
        "matched_payment_count": len(detail.payments),
        "activity_count": len(detail.activities),
        "activity_type_counts": type_counts,
    }


def _allowed_usd_strings(detail: ClaimDetailOut) -> set[str]:
    return {
        _format_usd(detail.billed_amount_cents),
        _format_usd(detail.expected_amount_cents),
        _format_usd(detail.paid_amount_cents),
        _format_usd(detail.remaining_owed_cents),
    }


def advisory_conflicts_with_ledger(texts: list[str], detail: ClaimDetailOut) -> bool:
    """True when model text invents cash or a Paid status the ledger does not support."""
    combined = " ".join(texts)
    allowed = _allowed_usd_strings(detail)
    for match in _USD_IN_TEXT.findall(combined):
        if match not in allowed:
            return True
    if detail.status != "Paid" and _PAID_AS_STATUS.search(combined):
        return True
    return False


def _fallback_claim_summary(detail: ClaimDetailOut) -> tuple[str, list[str], list[str]]:
    summary = (
        f"Workflow status is {detail.status} with "
        f"{_format_usd(detail.paid_amount_cents)} verified matched payments and "
        f"{_format_usd(detail.remaining_owed_cents)} remaining owed. "
        "Call notes stay local and are not sent to the model."
    )
    bullets = [
        f"Verified status: {detail.status}",
        f"Verified paid (matched remittances only): {_format_usd(detail.paid_amount_cents)}",
    ]
    next_steps = [
        "Use the financial truth bar and payments ledger; do not treat AI prose as cash.",
    ]
    return summary, bullets, next_steps


def build_claim_prompt_messages(detail: ClaimDetailOut) -> list[dict[str, str]]:
    """Construct an allowlisted prompt. Free text, claim numbers, and exact dates stay local."""
    verified_facts = _allowlisted_claim_facts(detail)

    system_prompt = (
        "You are a read-only ERISA healthcare claims recovery assistant.\n"
        "Strict rules:\n"
        "1. You are strictly read-only: you cannot change claim status, record payments, or run tools.\n"
        "2. Authoritative facts are ONLY inside <verified_claim_facts>. Never invent a status, "
        "payment, or dollar amount that is not listed there.\n"
        "3. Do not request or assume patient identifiers, claim numbers, exact calendar dates, "
        "or call-note text. Those stay local.\n"
        "4. Respond in JSON with keys: summary (string), bullets (array of strings), next_steps (array of strings). "
        "Only use dollar amounts copied from verified_claim_facts."
    )

    user_prompt = (
        "Recommend analyst next steps from verified ledger facts only.\n\n"
        f"<verified_claim_facts>\n{json.dumps(verified_facts, indent=2)}\n</verified_claim_facts>"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def build_dashboard_prompt_messages(dashboard: DashboardRecoveryOut) -> list[dict[str, str]]:
    """Construct PHI-free prompt messages from aggregate recovery metrics."""
    verified_metrics = {
        "selected_month": dashboard.month,
        "total_matched_recovered_usd": _format_usd(dashboard.total_matched_recovered_cents),
        "this_month_recovered_usd": _format_usd(dashboard.this_month_recovered_cents),
        "total_matched_payment_count": dashboard.total_matched_payment_count,
        "open_remaining_owed_usd": _format_usd(dashboard.open_remaining_owed_cents),
        "recovery_over_time": [
            {
                "month": b.month,
                "amount_usd": _format_usd(b.amount_cents),
                "payment_count": b.payment_count,
            }
            for b in dashboard.recovery_over_time
        ],
        "by_hospital": [
            {
                "account_id": h.account_id,
                "hospital_name": h.hospital_name,
                "amount_usd": _format_usd(h.amount_cents),
                "payment_count": h.payment_count,
            }
            for h in dashboard.by_hospital
        ],
        "by_payer": [
            {
                "payer_name": p.payer_name,
                "amount_usd": _format_usd(p.amount_cents),
                "payment_count": p.payment_count,
            }
            for p in dashboard.by_payer
        ],
        "unmatched_quarantine": {
            "count": dashboard.unmatched_quarantine.count,
            "total_amount_usd": _format_usd(dashboard.unmatched_quarantine.total_amount_cents),
        },
    }

    system_prompt = (
        "You are a read-only ERISA recovery operations analyst.\n"
        "Summarize the verified financial recovery metrics provided inside <verified_dashboard_facts>. "
        "Keep unmatched quarantined payments distinct from verified matched recovery. "
        "Respond in JSON with keys: narrative (string), highlights (array of strings)."
    )
    user_prompt = (
        f"<verified_dashboard_facts>\n{json.dumps(verified_metrics, indent=2)}\n</verified_dashboard_facts>"
    )
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def call_chat_completions(
    messages: list[dict[str, str]],
    *,
    settings: Settings,
    http_client: httpx.Client | None = None,
) -> str:
    """Invoke OpenAI-compatible POST {base}/chat/completions with no tools and strict timeouts."""
    if not settings.llm_configured:
        raise LlmUnavailableError("LLM endpoint is not configured (set LLM_BASE_URL and LLM_MODEL).")

    url = f"{settings.llm_base_url.rstrip('/')}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if settings.llm_api_key.strip():
        headers["Authorization"] = f"Bearer {settings.llm_api_key.strip()}"

    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "temperature": 0.1,
    }

    try:
        if http_client is not None:
            response = http_client.post(
                url,
                headers=headers,
                json=payload,
                timeout=settings.llm_timeout_seconds,
            )
        else:
            with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                response = client.post(url, headers=headers, json=payload)
    except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
        raise LlmUnavailableError("LLM provider is unreachable or timed out.") from exc
    except httpx.HTTPError as exc:
        raise LlmBadGatewayError("HTTP error communicating with LLM provider.") from exc

    if response.status_code >= 500:
        raise LlmUnavailableError(f"LLM upstream returned HTTP {response.status_code}.")
    if response.status_code >= 400:
        raise LlmBadGatewayError(f"LLM upstream rejected request (HTTP {response.status_code}).")

    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LlmBadGatewayError("Invalid response structure from LLM provider.") from exc

    if not isinstance(content, str) or not content.strip():
        raise LlmBadGatewayError("LLM provider returned empty content.")
    return content.strip()


def _parse_json_or_fallback(raw_text: str) -> dict | None:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def generate_claim_ai_summary(
    detail: ClaimDetailOut,
    *,
    settings: Settings,
    http_client: httpx.Client | None = None,
) -> ClaimAiSummaryOut:
    """Build PHI-scrubbed prompt, query LLM, and return structured read-only summary."""
    messages = build_claim_prompt_messages(detail)
    raw = call_chat_completions(messages, settings=settings, http_client=http_client)
    parsed = _parse_json_or_fallback(raw)

    if parsed and isinstance(parsed.get("summary"), str):
        summary = scrub_phi(parsed["summary"].strip())
        bullets = [scrub_phi(str(b)) for b in parsed.get("bullets", []) if str(b).strip()]
        next_steps = [scrub_phi(str(s)) for s in parsed.get("next_steps", []) if str(s).strip()]
    else:
        summary = scrub_phi(raw)
        bullets = []
        next_steps = []

    if advisory_conflicts_with_ledger([summary, *bullets, *next_steps], detail):
        summary, bullets, next_steps = _fallback_claim_summary(detail)

    return ClaimAiSummaryOut(
        claim_id=detail.id,
        summary=summary,
        bullets=bullets,
        next_steps=next_steps,
        verified_status=detail.status,
        verified_paid_amount_cents=detail.paid_amount_cents,
        verified_paid_amount_usd=_format_usd(detail.paid_amount_cents),
        remaining_owed_cents=detail.remaining_owed_cents,
        phi_redacted=True,
        read_only=True,
        model=settings.llm_model,
        generated_at=utc_now(),
    )


def generate_dashboard_ai_narrative(
    dashboard: DashboardRecoveryOut,
    *,
    settings: Settings,
    http_client: httpx.Client | None = None,
) -> DashboardAiNarrativeOut:
    """Build PHI-free dashboard prompt, query LLM, and return read-only executive narrative."""
    messages = build_dashboard_prompt_messages(dashboard)
    raw = call_chat_completions(messages, settings=settings, http_client=http_client)
    parsed = _parse_json_or_fallback(raw)

    if parsed and isinstance(parsed.get("narrative"), str):
        narrative = scrub_phi(parsed["narrative"].strip())
        highlights = [scrub_phi(str(h)) for h in parsed.get("highlights", []) if str(h).strip()]
    else:
        narrative = scrub_phi(raw)
        highlights = []

    return DashboardAiNarrativeOut(
        month=dashboard.month,
        narrative=narrative,
        highlights=highlights,
        phi_redacted=True,
        read_only=True,
        model=settings.llm_model,
        generated_at=utc_now(),
    )
