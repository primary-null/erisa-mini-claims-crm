"""Read-only AI summary & narrative service with PHI scrubbing and injection isolation."""

import ipaddress
import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx

from app.core.clock import business_today, utc_now
from app.core.config import Settings
from app.core.phi import scrub_phi
from app.schemas.ai import ClaimAiSummaryOut, DashboardAiNarrativeOut
from app.schemas.claim import ClaimDetailOut
from app.schemas.dashboard import DashboardRecoveryOut
from app.models.llm import PROVIDER_ZDR
from app.services import local_runtime
from app.services.llm_target import LlmTarget, env_local_target, settings_for_local_model

logger = logging.getLogger(__name__)

_USD_IN_TEXT = re.compile(r"\$[\d,]+(?:\.\d{2})?")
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


class LocalLlmUnavailableError(LlmUnavailableError):
    """503 from the local (loopback Ollama) path, with a stable machine-readable payload.

    Subclasses LlmUnavailableError so any caller that only knows the legacy
    503 contract keeps working.
    """

    def __init__(self, code: str, message: str, *, outcome: "LocalWarmupOutcome") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.outcome = outcome

    def to_detail(self) -> dict[str, Any]:
        """JSON-safe 503 detail. `error` is the human line the desk already renders."""
        return {
            "error": self.message,
            "code": self.code,
            "llm_model": self.outcome.llm_model,
            "llm_reachable": self.outcome.llm_reachable,
            "warmup": self.outcome.warmup_detail(),
            "retry_after_seconds": local_runtime.TAGS_CACHE_TTL_SECONDS,
        }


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
        "Only use dollar amounts copied from verified_claim_facts."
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
    target: LlmTarget | None = None,
) -> str:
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
        "temperature": 0.1,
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
    target: LlmTarget | None = None,
) -> ClaimAiSummaryOut:
    """Build PHI-scrubbed prompt, query LLM, and return structured read-only summary."""
    active = target or env_local_target(settings)
    messages = build_claim_prompt_messages(detail)
    raw = call_chat_completions(
        messages, settings=settings, http_client=http_client, target=active
    )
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
    messages = build_dashboard_prompt_messages(dashboard)
    raw = call_chat_completions(
        messages, settings=settings, http_client=http_client, target=active
    )
    parsed = _parse_json_or_fallback(raw)

    if parsed and isinstance(parsed.get("narrative"), str):
        narrative = scrub_phi(parsed["narrative"].strip())
        highlights = [scrub_phi(str(h)) for h in parsed.get("highlights", []) if str(h).strip()]
    else:
        narrative = scrub_phi(raw)
        highlights = []

    if advisory_conflicts_with_dashboard([narrative, *highlights], dashboard):
        narrative, highlights = _fallback_dashboard_narrative(dashboard)

    return DashboardAiNarrativeOut(
        month=dashboard.month,
        narrative=narrative,
        highlights=highlights,
        phi_redacted=True,
        read_only=True,
        model=active.model,
        generated_at=utc_now(),
    )


# ---------------------------------------------------------------------------
# Local dynamic path: probe -> (single-flight) warmup -> generate
# ---------------------------------------------------------------------------

T = TypeVar("T")

# Outcome labels returned in X-Local-LLM-Warmup and audit details (never PHI).
WARMUP_NOT_LOCAL = "not_local"
WARMUP_NOT_APPLICABLE = "not_applicable"
WARMUP_ALREADY_WARM = "already_warm"
WARMUP_WARMED = "warmed"
WARMUP_FAILED = "warmup_failed"

LOCAL_LLM_UNAVAILABLE = "local_llm_unavailable"

_LOOPBACK_HOSTNAMES = {"localhost"}

# One warmup at a time per process: a burst of AI clicks on a cold model
# loads it into VRAM once instead of queueing N parallel /api/generate loads.
_warmup_single_flight = threading.Lock()


@dataclass
class LocalWarmupOutcome:
    """What the local dynamic layer did before generating (no PHI, no secrets)."""

    status: str
    llm_model: str
    llm_reachable: bool | None = None
    warmup_attempted: bool = False
    warmup_ok: bool | None = None
    warmup_error: str | None = None
    notes: list[str] = field(default_factory=list)

    def warmup_detail(self) -> dict[str, Any]:
        detail: dict[str, Any] = {"status": self.status, "attempted": self.warmup_attempted}
        if self.warmup_ok is not None:
            detail["ok"] = self.warmup_ok
        if self.warmup_error:
            detail["error"] = self.warmup_error
        return detail


def is_local_llm_endpoint(settings: Settings) -> bool:
    """True when LLM_BASE_URL points at this workstation (loopback host)."""
    try:
        host = (urlparse(settings.llm_base_url.strip()).hostname or "").lower()
    except ValueError:
        return False
    if not host:
        return False
    if host in _LOOPBACK_HOSTNAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _safe_runtime(settings: Settings) -> dict[str, Any] | None:
    try:
        return local_runtime.get_local_runtime(settings)
    except Exception as exc:  # noqa: BLE001 - probing must never turn into a 500
        logger.warning("Local runtime probe raised %s; continuing", type(exc).__name__)
        return None


def _safe_warmup(settings: Settings) -> dict[str, Any]:
    try:
        return local_runtime.warmup_local_llm(settings)
    except Exception as exc:  # noqa: BLE001 - warmup must never turn into a 500
        logger.warning("Local warmup raised %s; continuing", type(exc).__name__)
        return {"ok": False, "warm": False, "error": "warmup_error"}


def _skipped_warmup(runtime: dict[str, Any] | None, model: str) -> LocalWarmupOutcome | None:
    if runtime and runtime["warmup_recommended"]:
        return None
    if runtime and runtime["llm_reachable"] and runtime["ollama_detected"]:
        return LocalWarmupOutcome(status=WARMUP_ALREADY_WARM, llm_model=model, llm_reachable=True)
    return LocalWarmupOutcome(status=WARMUP_NOT_APPLICABLE, llm_model=model)


def ensure_local_llm_ready(settings: Settings) -> LocalWarmupOutcome:
    """Probe the loopback Ollama runtime and warm the configured model at most once.

    Probes and warmup send no claim or dashboard data. Chat is attempted
    even when a probe or warmup fails.
    """
    model = settings.llm_model.strip()
    if not settings.llm_configured or not is_local_llm_endpoint(settings):
        return LocalWarmupOutcome(status=WARMUP_NOT_LOCAL, llm_model=model)

    runtime = _safe_runtime(settings)
    skipped = _skipped_warmup(runtime, model)
    if skipped is not None:
        return skipped

    contended = not _warmup_single_flight.acquire(blocking=False)
    if contended:
        _warmup_single_flight.acquire()
    try:
        if contended:
            # Another request was warming while we waited; re-check before loading again.
            runtime = _safe_runtime(settings)
            skipped = _skipped_warmup(runtime, model)
            if skipped is not None:
                return skipped
        warm = _safe_warmup(settings)
    finally:
        _warmup_single_flight.release()

    reachable_before = bool(runtime and runtime.get("llm_reachable"))
    if warm.get("ok"):
        if not warm.get("warm"):
            return LocalWarmupOutcome(status=WARMUP_NOT_APPLICABLE, llm_model=model)
        return LocalWarmupOutcome(
            status=WARMUP_WARMED,
            llm_model=model,
            llm_reachable=True,
            warmup_attempted=True,
            warmup_ok=True,
        )

    error = str(warm.get("error") or "unknown")
    return LocalWarmupOutcome(
        status=WARMUP_FAILED,
        llm_model=model,
        llm_reachable=reachable_before,
        warmup_attempted=True,
        warmup_ok=False,
        warmup_error=error,
    )


def run_with_local_warmup(
    generate: Callable[[], T],
    *,
    settings: Settings,
    target: LlmTarget | None = None,
) -> tuple[T, LocalWarmupOutcome]:
    """Warm the selected local model if needed, then run `generate` exactly once.

    ZDR (hosted), remote, and unconfigured endpoints pass straight through with
    no Ollama traffic and the legacy LlmUnavailableError (503) /
    LlmBadGatewayError (502) semantics.
    """
    active = target or env_local_target(settings)
    if active.provider == PROVIDER_ZDR:
        return generate(), LocalWarmupOutcome(status=WARMUP_NOT_LOCAL, llm_model=active.model)
    outcome = ensure_local_llm_ready(settings_for_local_model(settings, active.model))
    if outcome.status in (WARMUP_NOT_LOCAL, WARMUP_NOT_APPLICABLE):
        return generate(), outcome
    try:
        return generate(), outcome
    except LocalLlmUnavailableError:
        raise
    except LlmUnavailableError as exc:
        raise LocalLlmUnavailableError(
            LOCAL_LLM_UNAVAILABLE,
            f"Local AI ({outcome.llm_model}) did not finish in time or is overloaded. "
            "Try again shortly; claim and cash data are unaffected.",
            outcome=outcome,
        ) from exc
