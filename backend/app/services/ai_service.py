"""Read-only AI summary & narrative service with PHI scrubbing and injection isolation."""

import json
import logging
import re
from datetime import date, datetime
from time import perf_counter
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.clock import business_today, utc_now
from app.core.config import Settings
from app.core.phi import scrub_phi
from app.schemas.ai import ClaimAiSummaryOut, DashboardAiNarrativeOut
from app.schemas.claim import ClaimDetailOut
from app.schemas.dashboard import DashboardRecoveryOut
from app.models.llm import PROVIDER_ZDR
from app.services.llm_target import LlmTarget, env_local_target
from app.services.normalization import deadline_applies

logger = logging.getLogger(__name__)

_USD_IN_TEXT = re.compile(r"\$[\d,]+(?:\.\d{2})?")
_DISPLAY_ALIAS = re.compile(r"\b(?:Hospital|Payer) [0-9]+\b", re.IGNORECASE)
_CLAIM_HOSPITAL_ALIAS = "Hospital 1"
_CLAIM_PAYER_ALIAS = "Payer 1"
_PAID_AS_STATUS = re.compile(
    r"\b(?:is|as|marked|status)\s+Paid\b|\bPaid\s+(?:in\s+full|status|claim)\b",
    re.IGNORECASE,
)


class LlmUnavailableError(RuntimeError):
    """Raised when LLM is unconfigured or unreachable (HTTP 503)."""


class LlmBadGatewayError(RuntimeError):
    """Raised when LLM returns an upstream error or invalid payload (HTTP 502)."""


ZDR_UNCONFIGURED = "zdr_unconfigured"
ZDR_UNREACHABLE = "zdr_unreachable"
ZDR_UPSTREAM_UNAVAILABLE = "zdr_upstream_unavailable"


class RemoteLlmUnavailableError(LlmUnavailableError):
    """503 from the ZDR hosted path with a stable code (never echoes upstream bodies)."""

    def __init__(self, code: str, message: str, *, llm_model: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.llm_model = llm_model

    def to_detail(self) -> dict[str, Any]:
        return {
            "error": self.message,
            "code": self.code,
            "provider": PROVIDER_ZDR,
            "llm_model": self.llm_model,
        }


def _format_usd(cents: int) -> str:
    return f"${cents / 100:,.2f}"


def _deadline_bucket(status: str, days_until: int | None) -> str:
    if not deadline_applies(status):
        return "appeal_filed_deadline_met"
    if days_until is None:
        return "missing_or_invalid_denial_received_date"
    if days_until < 0:
        return "expired"
    if days_until <= 30:
        return "urgent_0_to_30_days"
    return "standard_over_30_days"


def _relative_days(value: date | datetime | None) -> int | None:
    if value is None:
        return None
    day = value.date() if isinstance(value, datetime) else value
    return (business_today() - day).days


def _allowlisted_claim_facts(detail: ClaimDetailOut) -> dict:
    type_counts: dict[str, int] = {}
    for act in detail.activities:
        type_counts[act.type] = type_counts.get(act.type, 0) + 1
    return {
        "hospital_name": _CLAIM_HOSPITAL_ALIAS,
        "payer_name": _CLAIM_PAYER_ALIAS if detail.payer else "Unknown Payer",
        "verified_status": detail.status,
        "billed_amount_usd": _format_usd(detail.billed_amount_cents),
        "expected_amount_usd": _format_usd(detail.expected_amount_cents),
        "verified_paid_amount_usd": _format_usd(detail.paid_amount_cents),
        "remaining_owed_usd": _format_usd(detail.remaining_owed_cents),
        "days_until_deadline": detail.days_until_deadline,
        "deadline_bucket": _deadline_bucket(detail.status, detail.days_until_deadline),
        "data_quality_flags": detail.data_quality_flags,
        "matched_payment_count": len(detail.payments),
        "activity_count": len(detail.activities),
        "activity_type_counts": type_counts,
        "status_history": [
            {
                "previous_status": row.previous_status,
                "new_status": row.new_status,
                "source": row.source,
                "days_ago": _relative_days(row.changed_at),
            }
            for row in detail.status_history
        ],
        "activity_timeline": [
            {
                "type": act.type,
                "days_ago": _relative_days(act.activity_date),
            }
            for act in detail.activities
        ],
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


def _dashboard_allowed_usd(dashboard: DashboardRecoveryOut) -> set[str]:
    amounts = {
        dashboard.total_matched_recovered_cents,
        dashboard.this_month_recovered_cents,
        dashboard.open_remaining_owed_cents,
        dashboard.unmatched_quarantine.total_amount_cents,
        dashboard.unmatched_quarantine.held_reversal_cents,
    }
    amounts.update(b.amount_cents for b in dashboard.recovery_over_time)
    amounts.update(h.amount_cents for h in dashboard.by_hospital)
    amounts.update(p.amount_cents for p in dashboard.by_payer)
    return {_format_usd(cents) for cents in amounts}


def advisory_conflicts_with_dashboard(texts: list[str], dashboard: DashboardRecoveryOut) -> bool:
    """True when narrative invents a dollar amount that is not in the dashboard ledger."""
    allowed = _dashboard_allowed_usd(dashboard)
    combined = " ".join(texts)
    return any(match not in allowed for match in _USD_IN_TEXT.findall(combined))


def _fallback_dashboard_narrative(dashboard: DashboardRecoveryOut) -> tuple[str, list[str]]:
    narrative = (
        f"Matched recoveries total {_format_usd(dashboard.total_matched_recovered_cents)} "
        f"across {dashboard.total_matched_payment_count} payments. "
        f"Open remaining owed is {_format_usd(dashboard.open_remaining_owed_cents)}. "
        f"Unmatched quarantine holds {_format_usd(dashboard.unmatched_quarantine.total_amount_cents)}."
    )
    highlights = [
        f"Period {dashboard.month}: {_format_usd(dashboard.this_month_recovered_cents)} recovered in the KPI month.",
        f"Unmatched payments: {dashboard.unmatched_quarantine.count}",
    ]
    return narrative, highlights


def _fallback_claim_summary(detail: ClaimDetailOut) -> tuple[str, list[str], list[str]]:
    history_n = len(detail.status_history)
    activity_n = len(detail.activities)
    summary = (
        f"Workflow status is {detail.status} with "
        f"{_format_usd(detail.paid_amount_cents)} verified matched payments, "
        f"{_format_usd(detail.remaining_owed_cents)} remaining owed, "
        f"{history_n} status changes, and {activity_n} logged activities. "
        "Call-note text stays local and is not sent to the model."
    )
    bullets = [
        f"Verified status: {detail.status}",
        f"Verified paid (matched remittances only): {_format_usd(detail.paid_amount_cents)}",
        f"Status history events: {history_n}; activity events: {activity_n}",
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
        "3. Summarize the claim's workflow history using status_history and activity_timeline "
        "(relative days_ago only). Do not request or assume patient identifiers, claim numbers, "
        "exact calendar dates, or call-note text. Those stay local.\n"
        "4. Respond in JSON with keys: summary (string), bullets (array of strings), next_steps (array of strings). "
        "Only use dollar amounts copied from verified_claim_facts. "
        "Copy hospital and payer aliases exactly when referring to them."
    )

    user_prompt = (
        "Write a concise analyst brief of this claim's history and recommend next steps "
        "from verified ledger facts only.\n\n"
        f"<verified_claim_facts>\n{json.dumps(verified_facts, indent=2)}\n</verified_claim_facts>"
    )

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def _build_dashboard_prompt(
    dashboard: DashboardRecoveryOut,
) -> tuple[list[dict[str, str]], dict[str, str]]:
    """Construct aggregate prompt messages and a local map of their display aliases."""
    hospitals = {f"Hospital {i}": h for i, h in enumerate(dashboard.by_hospital, start=1)}
    payers = {f"Payer {i}": p for i, p in enumerate(dashboard.by_payer, start=1)}
    aliases = {
        **{alias: hospital.hospital_name for alias, hospital in hospitals.items()},
        **{alias: payer.payer_name for alias, payer in payers.items()},
    }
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
                "hospital_name": alias,
                "amount_usd": _format_usd(h.amount_cents),
                "payment_count": h.payment_count,
            }
            for alias, h in hospitals.items()
        ],
        "by_payer": [
            {
                "payer_name": alias,
                "amount_usd": _format_usd(p.amount_cents),
                "payment_count": p.payment_count,
            }
            for alias, p in payers.items()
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
        "Respond in JSON with keys: narrative (string), highlights (array of strings). "
        "Copy hospital and payer aliases exactly when referring to them."
    )
    user_prompt = (
        f"<verified_dashboard_facts>\n{json.dumps(verified_metrics, indent=2)}\n</verified_dashboard_facts>"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    return messages, aliases


def call_chat_completions(
    messages: list[dict[str, str]],
    *,
    settings: Settings,
    http_client: httpx.Client | None = None,
    target: LlmTarget | None = None,
) -> str | None:
    """Invoke OpenAI-compatible POST {base}/chat/completions with no tools and strict timeouts.

    ``target`` is the desk's active provider/model (see llm_target.resolve_llm_target);
    without it, env LLM_* settings are used. For ZDR, the request goes to
    LLM_ZDR_BASE_URL with the ZDR bearer key; request/response bodies are never
    logged or persisted.
    """
    active = target or env_local_target(settings)
    zdr = active.provider == PROVIDER_ZDR
    if not active.configured:
        if zdr:
            raise RemoteLlmUnavailableError(
                ZDR_UNCONFIGURED,
                "ZDR provider is selected but not configured "
                "(set LLM_ZDR_BASE_URL as https, LLM_ZDR_API_KEY, and LLM_ZDR_MODEL).",
                llm_model=active.model,
            )
        raise LlmUnavailableError("LLM endpoint is not configured (set LLM_BASE_URL and LLM_MODEL).")

    url = active.chat_completions_url()
    headers = {"Content-Type": "application/json"}
    if active.api_key:
        headers["Authorization"] = f"Bearer {active.api_key}"

    payload = {
        "model": active.model,
        "messages": messages,
    }

    try:
        if http_client is not None:
            response = http_client.post(
                url,
                headers=headers,
                json=payload,
                timeout=active.timeout_seconds,
            )
        else:
            with httpx.Client(timeout=active.timeout_seconds) as client:
                response = client.post(url, headers=headers, json=payload)
    except (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError) as exc:
        if zdr:
            logger.warning("ZDR chat completion failed: %s", type(exc).__name__)
            raise RemoteLlmUnavailableError(
                ZDR_UNREACHABLE,
                f"ZDR AI ({active.model}) is unreachable or timed out. "
                "Claim and cash data are unaffected.",
                llm_model=active.model,
            ) from exc
        raise LlmUnavailableError("LLM provider is unreachable or timed out.") from exc
    except httpx.HTTPError as exc:
        raise LlmBadGatewayError("HTTP error communicating with LLM provider.") from exc

    if response.status_code >= 500:
        if zdr:
            logger.warning("ZDR chat completion returned HTTP %s", response.status_code)
            raise RemoteLlmUnavailableError(
                ZDR_UPSTREAM_UNAVAILABLE,
                f"ZDR AI ({active.model}) is temporarily unavailable "
                f"(HTTP {response.status_code}). Claim and cash data are unaffected.",
                llm_model=active.model,
            )
        raise LlmUnavailableError(f"LLM upstream returned HTTP {response.status_code}.")
    if response.status_code >= 400:
        model_missing = response.status_code == 404
        if not model_missing:
            try:
                body = response.json()
            except ValueError:
                body = None
            error = body.get("error") if isinstance(body, dict) else None
            if isinstance(error, dict):
                model_missing = error.get("code") == "model_not_found"
        if model_missing:
            host = urlparse(url).hostname
            raise LlmBadGatewayError(
                f"Model '{active.model}' is not available on the AI server at {host}."
            )
        if zdr:
            logger.warning("ZDR chat completion rejected with HTTP %s", response.status_code)
        raise LlmBadGatewayError(f"LLM upstream rejected request (HTTP {response.status_code}).")

    try:
        data = response.json()
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError, RecursionError):
        return None

    if not isinstance(content, str) or not content.strip():
        return None
    return content.strip()


def _strip_code_fence(raw_text: str) -> str:
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 3:
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned


def _parse_json_or_fallback(raw_text: str | None) -> dict:
    if raw_text is None:
        return {}
    cleaned = _strip_code_fence(raw_text)
    try:
        parsed = json.loads(cleaned)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, RecursionError):
        return {}


def _plain_text_reply(raw_text: str | None) -> str | None:
    """Return a prose reply as-is when the model ignored the JSON instruction.

    Smaller local models often answer in plain sentences. That text is still checked
    against the ledger and scrubbed like any other model text. Replies that are JSON
    but have the wrong shape are not prose and get the deterministic fallback instead.
    """
    if raw_text is None or not raw_text.strip():
        return None
    try:
        json.loads(_strip_code_fence(raw_text))
    except (ValueError, RecursionError):
        return raw_text.strip()
    return None


def _model_text_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item.strip()]


def _clean_model_text(text: str, aliases: dict[str, str]) -> str:
    # JSON decoders can accept escaped lone surrogates that cannot be sent as UTF-8.
    cleaned = scrub_phi(text.strip().encode("utf-8", errors="replace").decode("utf-8"))
    # Names are restored after the dollar check and PHI scrub of the model's text, so a
    # name is only swapped back in when it would pass those checks itself. Otherwise the
    # reply keeps the placeholder; the page still shows the real name beside it.
    safe = {alias: name for alias, name in aliases.items() if _is_safe_display_name(name)}
    restored = _DISPLAY_ALIAS.sub(lambda match: safe.get(match[0].title(), match[0]), cleaned)
    # A name can pass on its own and still form sensitive text with the words around it
    # ("$Hospital 1" next to a name like "123.45"). The final text must pass both checks
    # again, or the reply keeps every placeholder.
    new_amounts = set(_USD_IN_TEXT.findall(restored)) - set(_USD_IN_TEXT.findall(cleaned))
    if new_amounts or scrub_phi(restored) != restored:
        return cleaned
    return restored


def _is_safe_display_name(name: str) -> bool:
    return bool(name) and scrub_phi(name) == name and not _USD_IN_TEXT.search(name)


def _log_ai_call(route: str, model: str, duration_ms: float, outcome: str) -> None:
    logger.info(
        "ai call route=%s model=%r duration_ms=%.2f outcome=%s",
        route, model, duration_ms, outcome,
    )


def _call_for_brief(
    route: str,
    messages: list[dict[str, str]],
    settings: Settings,
    http_client: httpx.Client | None,
    target: LlmTarget,
) -> tuple[str | None, float]:
    started = perf_counter()
    try:
        raw = call_chat_completions(
            messages, settings=settings, http_client=http_client, target=target
        )
    except Exception:
        _log_ai_call(route, target.model, (perf_counter() - started) * 1000, "error")
        raise
    return raw, (perf_counter() - started) * 1000


def generate_claim_ai_summary(
    detail: ClaimDetailOut,
    *,
    settings: Settings,
    http_client: httpx.Client | None = None,
    target: LlmTarget | None = None,
) -> ClaimAiSummaryOut:
    """Build PHI-scrubbed prompt, query LLM, and return structured read-only summary."""
    active = target or env_local_target(settings)
    messages = build_claim_prompt_messages(detail)
    route = "/api/claims/{claim_id}/ai-summary"
    raw, duration_ms = _call_for_brief(route, messages, settings, http_client, active)
    parsed = _parse_json_or_fallback(raw)

    summary = parsed.get("summary") if parsed else _plain_text_reply(raw)
    bullets = _model_text_list(parsed.get("bullets"))
    next_steps = _model_text_list(parsed.get("next_steps"))
    fallback = not isinstance(summary, str) or not summary.strip() or advisory_conflicts_with_ledger(
        [summary, *bullets, *next_steps], detail
    )
    if fallback:
        summary, bullets, next_steps = _fallback_claim_summary(detail)
    else:
        aliases = {_CLAIM_HOSPITAL_ALIAS: detail.account.hospital_name}
        if detail.payer:
            aliases[_CLAIM_PAYER_ALIAS] = detail.payer.name
        summary = _clean_model_text(summary, aliases)
        bullets = [_clean_model_text(item, aliases) for item in bullets]
        next_steps = [_clean_model_text(item, aliases) for item in next_steps]

    _log_ai_call(route, active.model, duration_ms, "fallback" if fallback else "success")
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
        model=active.model,
        generated_at=utc_now(),
    )


def generate_dashboard_ai_narrative(
    dashboard: DashboardRecoveryOut,
    *,
    settings: Settings,
    http_client: httpx.Client | None = None,
    target: LlmTarget | None = None,
) -> DashboardAiNarrativeOut:
    """Build PHI-free dashboard prompt, query LLM, and return read-only executive narrative."""
    active = target or env_local_target(settings)
    messages, aliases = _build_dashboard_prompt(dashboard)
    route = "/api/dashboard/ai-narrative"
    raw, duration_ms = _call_for_brief(route, messages, settings, http_client, active)
    parsed = _parse_json_or_fallback(raw)

    narrative = parsed.get("narrative") if parsed else _plain_text_reply(raw)
    highlights = _model_text_list(parsed.get("highlights"))
    fallback = (
        not isinstance(narrative, str)
        or not narrative.strip()
        or advisory_conflicts_with_dashboard([narrative, *highlights], dashboard)
    )
    if fallback:
        narrative, highlights = _fallback_dashboard_narrative(dashboard)
    else:
        narrative = _clean_model_text(narrative, aliases)
        highlights = [_clean_model_text(item, aliases) for item in highlights]

    _log_ai_call(route, active.model, duration_ms, "fallback" if fallback else "success")
    return DashboardAiNarrativeOut(
        month=dashboard.month,
        narrative=narrative,
        highlights=highlights,
        phi_redacted=True,
        read_only=True,
        model=active.model,
        generated_at=utc_now(),
    )
