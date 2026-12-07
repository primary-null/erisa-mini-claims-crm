"""OpenAI-compatible runtime inspection, model catalog, and optional Ollama warmup.

Model-list reads are cached in process for 15s. SQLite retains the last-known
catalog across restarts and failed probes.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.clock import utc_now
from app.core.config import Settings
from app.models.llm import (
    ICON_CLOUD,
    ICON_CPU,
    ICON_GPU,
    PROVIDER_LOCAL,
    PROVIDER_ZDR,
    TIER_BULK,
    TIER_COMPACT,
    TIER_WORK,
    TIERS,
    LlmModelCatalog,
)
from app.services.llm_target import (
    LlmTarget,
    env_local_target,
    get_desk_choice,
    normalize_openai_base,
    resolve_llm_target,
    set_llm_desk_choice,
)

logger = logging.getLogger(__name__)

TAGS_CACHE_TTL_SECONDS = 15
TAGS_PROBE_TIMEOUT_SECONDS = 2.0

# Compact/work VRAM budget (~8 GiB class). Leave ~1 GiB for KV cache/driver.
VRAM_BUDGET_BYTES = 7 * 1024**3
COMPACT_MAX_BILLIONS = 4.5
WORK_MAX_BILLIONS = 9.5
_DETAILS_JSON_MAX_CHARS = 4000

HARDWARE_HINT: dict[str, Any] = {
    "profile": "local-workstation",
    "ram_gb_hint": 16,
    "gpu_hint": "consumer GPU, limited VRAM",
    "note": (
        "Compact and work tiers are meant to fit a typical 8 GiB-class GPU. "
        "Bulk models often spill to CPU and warm slowly."
    ),
}


@dataclass(frozen=True)
class _TagsEntry:
    monotonic_at: float
    fetched_at: datetime
    models: tuple[dict[str, Any], ...] | None  # None = 2xx but unparseable payload


@dataclass(frozen=True)
class TagsProbe:
    cached: bool
    models: tuple[dict[str, Any], ...] | None = None
    fetched_at: datetime | None = None


_cache_lock = threading.Lock()
_tags_cache: dict[str, _TagsEntry] = {}
_remote_probe_cache: dict[str, tuple[float, bool]] = {}
_openai_models_cache: dict[str, _TagsEntry] = {}
_warm_models: set[tuple[str, str]] = set()


class LocalLlmNotConfiguredError(RuntimeError):
    """Raised when local LLM runtime settings are missing."""


class ModelSelectionError(ValueError):
    """Invalid POST /api/local/models/select request (HTTP status + stable code)."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def clear_runtime_cache() -> None:
    """Clear the in-process Ollama /api/tags cache, remote probe cache, and warmup state."""
    with _cache_lock:
        _tags_cache.clear()
        _remote_probe_cache.clear()
        _openai_models_cache.clear()
        _warm_models.clear()


def derive_ollama_origin(llm_base_url: str) -> str:
    """Derive the Ollama server origin by stripping a trailing /v1 path segment."""
    trimmed = normalize_openai_base(llm_base_url)
    if trimmed.lower().endswith("/v1"):
        return trimmed[:-3].rstrip("/")
    return trimmed


def _format_timeout(timeout_seconds: float) -> int | float:
    value = float(timeout_seconds)
    return int(value) if value.is_integer() else value


def _extract_models(payload: Any) -> tuple[dict[str, Any], ...] | None:
    """Keep only the non-secret fields we persist: name, size, details."""
    if not isinstance(payload, dict):
        return None
    models = payload.get("models")
    if not isinstance(models, list):
        return None
    out: list[dict[str, Any]] = []
    for item in models:
        if not isinstance(item, dict):
            continue
        name = item.get("name") or item.get("model")
        if not isinstance(name, str) or not name.strip():
            continue
        size = item.get("size")
        details = item.get("details")
        out.append(
            {
                "name": name.strip(),
                "size": size if isinstance(size, int) and not isinstance(size, bool) else None,
                "details": details if isinstance(details, dict) else {},
            }
        )
    return tuple(out)


def probe_ollama_tags(
    origin: str,
    *,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> TagsProbe:
    """GET {origin}/api/tags with a 15-second in-memory cache."""
    current_time = time.monotonic() if now is None else now
    with _cache_lock:
        cached = _tags_cache.get(origin)
        if cached is not None and (current_time - cached.monotonic_at) < TAGS_CACHE_TTL_SECONDS:
            return TagsProbe(True, cached.models, cached.fetched_at)

    tags_url = f"{origin}/api/tags"
    try:
        if http_client is not None:
            response = http_client.get(tags_url, timeout=TAGS_PROBE_TIMEOUT_SECONDS)
        else:
            with httpx.Client(timeout=TAGS_PROBE_TIMEOUT_SECONDS) as client:
                response = client.get(tags_url)
    except httpx.HTTPError as exc:
        logger.warning("Local Ollama tags probe failed for %s: %s", origin, type(exc).__name__)
        return TagsProbe(False)

    if not response.is_success:
        return TagsProbe(False)

    try:
        models = _extract_models(response.json())
    except ValueError:
        models = None

    entry = _TagsEntry(current_time, utc_now(), models)
    with _cache_lock:
        _tags_cache[origin] = entry
    return TagsProbe(False, entry.models, entry.fetched_at)


def probe_openai_models(
    target: LlmTarget,
    *,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> _TagsEntry | None:
    """Read model IDs from GET /models. None means the probe was inconclusive."""
    base = normalize_openai_base(target.base_url)
    current_time = time.monotonic() if now is None else now
    with _cache_lock:
        cached = _openai_models_cache.get(base)
        if cached is not None and current_time - cached.monotonic_at < TAGS_CACHE_TTL_SECONDS:
            return cached

    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    url = f"{base}/models"
    try:
        if http_client is not None:
            response = http_client.get(url, headers=headers, timeout=TAGS_PROBE_TIMEOUT_SECONDS)
        else:
            with httpx.Client(timeout=TAGS_PROBE_TIMEOUT_SECONDS) as client:
                response = client.get(url, headers=headers)
        if not response.is_success:
            return None
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None

    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        return None
    models = tuple(
        {"name": item["id"]}
        for item in data
        if isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip()
    )
    entry = _TagsEntry(current_time, utc_now(), models)
    with _cache_lock:
        _openai_models_cache[base] = entry
    return entry


def check_zdr_reachable(
    target: LlmTarget,
    *,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> bool:
    """GET {zdr_base}/models (bearer auth, no PHI), cached 15s. True if the host answers <500.

    Response bodies are never read or logged.
    """
    if not target.configured:
        return False
    base = normalize_openai_base(target.base_url)
    current_time = time.monotonic() if now is None else now
    with _cache_lock:
        cached = _remote_probe_cache.get(base)
        if cached is not None and (current_time - cached[0]) < TAGS_CACHE_TTL_SECONDS:
            return cached[1]

    headers = {"Authorization": f"Bearer {target.api_key}"} if target.api_key else {}
    url = f"{base}/models"
    try:
        if http_client is not None:
            response = http_client.get(url, headers=headers, timeout=TAGS_PROBE_TIMEOUT_SECONDS)
        else:
            with httpx.Client(timeout=TAGS_PROBE_TIMEOUT_SECONDS) as client:
                response = client.get(url, headers=headers)
        reachable = response.status_code < 500
        if not reachable:
            logger.warning("ZDR models probe returned HTTP %s", response.status_code)
    except httpx.HTTPError as exc:
        logger.warning("ZDR models probe failed: %s", type(exc).__name__)
        reachable = False

    with _cache_lock:
        _remote_probe_cache[base] = (current_time, reachable)
    return reachable


# ---------------------------------------------------------------------------
# Tiering (~8 GiB VRAM class)
# ---------------------------------------------------------------------------

_PARAM_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([BbMm])\s*$")
_NAME_SIZE_RE = re.compile(r"(?:^|[:\-_/])(\d+(?:\.\d+)?)b(?=$|[\-_.:])")


def _billions_from_parameter_size(parameter_size: str | None) -> float | None:
    if not parameter_size:
        return None
    match = _PARAM_SIZE_RE.match(parameter_size)
    if not match:
        return None
    value = float(match.group(1))
    return value / 1000.0 if match.group(2).lower() == "m" else value


def _billions_from_name(name: str) -> float | None:
    sizes = [float(m) for m in _NAME_SIZE_RE.findall(name.lower())]
    return max(sizes) if sizes else None


def _tier_from_billions(billions: float) -> str:
    if billions <= COMPACT_MAX_BILLIONS:
        return TIER_COMPACT
    if billions <= WORK_MAX_BILLIONS:
        return TIER_WORK
    return TIER_BULK


def classify_model(
    name: str,
    *,
    parameter_size: str | None = None,
    size_bytes: int | None = None,
) -> tuple[str, bool, str]:
    """Return (tier, fits_vram_hint, icon_hint) for a local Ollama model.

    Signal order: details.parameter_size ("3.2B") > size tag in the name
    (":7b", ":26b") > on-disk size > default work.
    Bulk models are still listed and selectable; they just do not fit VRAM.
    """
    billions = _billions_from_parameter_size(parameter_size)
    if billions is None:
        billions = _billions_from_name(name)
    if billions is not None:
        tier = _tier_from_billions(billions)
    elif size_bytes is not None:
        if size_bytes <= 3 * 1024**3:
            tier = TIER_COMPACT
        elif size_bytes <= VRAM_BUDGET_BYTES:
            tier = TIER_WORK
        else:
            tier = TIER_BULK
    else:
        tier = TIER_WORK

    fits = tier != TIER_BULK and (size_bytes is None or size_bytes <= VRAM_BUDGET_BYTES)
    return tier, fits, ICON_GPU if fits else ICON_CPU


def canonical_model_name(name: str) -> str:
    """Apply Ollama's case and default-tag rules when matching installed models."""
    trimmed = name.strip().lower()
    if trimmed and ":" not in trimmed.rsplit("/", 1)[-1]:
        return f"{trimmed}:latest"
    return trimmed


# ---------------------------------------------------------------------------
# Persisted catalog
# ---------------------------------------------------------------------------


def _details_json(details: dict[str, Any]) -> str | None:
    if not details:
        return None
    raw = json.dumps(details, sort_keys=True, default=str)
    return raw if len(raw) <= _DETAILS_JSON_MAX_CHARS else None


def _upsert_catalog_row(db: Session, values: dict[str, Any]) -> None:
    stmt = sqlite_insert(LlmModelCatalog).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=[LlmModelCatalog.source, LlmModelCatalog.name],
        set_={k: stmt.excluded[k] for k in values if k not in ("source", "name")},
    )
    db.execute(stmt)


def sync_local_catalog(
    db: Session, models: tuple[dict[str, Any], ...], seen_at: datetime
) -> None:
    """Upsert models from a successful model listing and drop ones no longer served.

    Only called after a successful, parseable tags response: an outage or a
    malformed payload never removes last-known rows.
    """
    names: list[str] = []
    for item in models:
        name = item["name"]
        details = item.get("details") or {}
        parameter_size = details.get("parameter_size")
        parameter_size = parameter_size if isinstance(parameter_size, str) else None
        family = details.get("family")
        family = family if isinstance(family, str) else None
        size_bytes = item.get("size")
        tier, fits, icon = classify_model(
            name, parameter_size=parameter_size, size_bytes=size_bytes
        )
        _upsert_catalog_row(
            db,
            {
                "name": name,
                "source": PROVIDER_LOCAL,
                "tier": tier,
                "parameter_size": parameter_size,
                "size_bytes": size_bytes,
                "family": family,
                "fits_vram_hint": fits,
                "icon_hint": icon,
                "last_seen_at": seen_at,
                "details_json": _details_json(details),
            },
        )
        names.append(name)

    prune = delete(LlmModelCatalog).where(LlmModelCatalog.source == PROVIDER_LOCAL)
    if names:
        prune = prune.where(LlmModelCatalog.name.not_in(names))
    db.execute(prune)


def sync_zdr_catalog(db: Session, settings: Settings) -> None:
    """Keep exactly one zdr row (LLM_ZDR_MODEL) while ZDR is configured; none otherwise."""
    if settings.zdr_configured:
        name = settings.llm_zdr_model.strip()
        _upsert_catalog_row(
            db,
            {
                "name": name,
                "source": PROVIDER_ZDR,
                "tier": TIER_WORK,
                "parameter_size": None,
                "size_bytes": None,
                "family": None,
                "fits_vram_hint": True,
                "icon_hint": ICON_CLOUD,
                "last_seen_at": utc_now(),
                "details_json": None,
            },
        )
        db.execute(
            delete(LlmModelCatalog).where(
                LlmModelCatalog.source == PROVIDER_ZDR, LlmModelCatalog.name != name
            )
        )
    else:
        db.execute(delete(LlmModelCatalog).where(LlmModelCatalog.source == PROVIDER_ZDR))


@dataclass(frozen=True)
class CatalogRefresh:
    llm_reachable: bool
    ollama_tags_cached: bool
    is_ollama: bool


def refresh_catalog(
    db: Session,
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> CatalogRefresh:
    """Persist model IDs from the configured server and sync the ZDR row. Commits."""
    reachable = False
    cached = False
    is_ollama = False
    if settings.llm_base_url.strip():
        origin = derive_ollama_origin(settings.llm_base_url)
        probe = probe_ollama_tags(origin, http_client=http_client, now=now)
        is_ollama = probe.models is not None
        if probe.models is not None and probe.fetched_at is not None:
            sync_local_catalog(db, probe.models, probe.fetched_at)
            reachable, cached = True, probe.cached
        else:
            entry = probe_openai_models(env_local_target(settings), http_client=http_client, now=now)
            if entry is not None and entry.models is not None:
                sync_local_catalog(db, entry.models, entry.fetched_at)
                reachable = True
    sync_zdr_catalog(db, settings)
    db.commit()
    return CatalogRefresh(reachable, cached, is_ollama)


def _tier_rank(tier: str) -> int:
    return TIERS.index(tier) if tier in TIERS else len(TIERS)


def list_catalog(db: Session) -> list[LlmModelCatalog]:
    rows = list(db.scalars(select(LlmModelCatalog)).all())
    rows.sort(
        key=lambda r: (0 if r.source == PROVIDER_LOCAL else 1, _tier_rank(r.tier), r.name.lower())
    )
    return rows


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat() + "Z"


def build_models_envelope(
    db: Session,
    settings: Settings,
    *,
    refresh: CatalogRefresh,
) -> dict[str, Any]:
    """GET /api/local/models body. Never includes URLs or keys."""
    choice = get_desk_choice(db)
    if choice is not None and choice.admin_set:
        provider = choice.provider
        selected = choice.model
    else:
        provider = PROVIDER_LOCAL
        selected = settings.llm_model.strip()

    refreshed_at = db.scalar(
        select(func.max(LlmModelCatalog.last_seen_at)).where(
            LlmModelCatalog.source == PROVIDER_LOCAL
        )
    )
    return {
        "provider": provider,
        "selected_model": selected,
        "zdr_configured": settings.zdr_configured,
        "llm_reachable": refresh.llm_reachable,
        "catalog": [
            {
                "name": row.name,
                "source": row.source,
                "tier": row.tier,
                "parameter_size": row.parameter_size,
                "size_bytes": row.size_bytes,
                "family": row.family,
                "fits_vram_hint": bool(row.fits_vram_hint),
                "icon_hint": row.icon_hint,
                "last_seen_at": _iso(row.last_seen_at),
            }
            for row in list_catalog(db)
        ],
        "cache": {
            "persisted": True,
            "ollama_tags_cached": refresh.ollama_tags_cached,
            "ttl_seconds": TAGS_CACHE_TTL_SECONDS,
            "catalog_refreshed_at": _iso(refreshed_at),
        },
    }


def get_models_envelope(
    db: Session,
    settings: Settings,
    *,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    refresh = refresh_catalog(db, settings, http_client=http_client, now=now)
    return build_models_envelope(db, settings, refresh=refresh)


def select_desk_model(
    db: Session,
    settings: Settings,
    *,
    provider: str,
    model: str,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Validate and persist the desk's provider/model; return the GET envelope.

    Raises ModelSelectionError (422) when the provider or model is not usable.
    """
    requested = model.strip()
    refresh = refresh_catalog(db, settings, http_client=http_client, now=now)

    if provider == PROVIDER_ZDR:
        if not settings.zdr_configured:
            raise ModelSelectionError(
                422,
                "zdr_unconfigured",
                "ZDR provider is not configured (set LLM_ZDR_BASE_URL as https, "
                "LLM_ZDR_API_KEY, and LLM_ZDR_MODEL).",
            )
        zdr_names = {
            row.name
            for row in db.scalars(
                select(LlmModelCatalog).where(LlmModelCatalog.source == PROVIDER_ZDR)
            )
        }
        if not requested:
            requested = settings.llm_zdr_model.strip()
        if requested != settings.llm_zdr_model.strip() and requested not in zdr_names:
            raise ModelSelectionError(
                422, "model_not_in_catalog", "Model is not the configured ZDR model."
            )
        chosen = requested
    elif provider == PROVIDER_LOCAL:
        if not settings.llm_base_url.strip():
            raise ModelSelectionError(
                422, "local_unconfigured", "Local LLM is not configured (set LLM_BASE_URL)."
            )
        if not requested:
            raise ModelSelectionError(422, "model_required", "Model is required.")
        local_rows = list(
            db.scalars(select(LlmModelCatalog).where(LlmModelCatalog.source == PROVIDER_LOCAL))
        )
        match = next((row for row in local_rows if row.name == requested), None)
        if match is None and refresh.is_ollama:
            wanted = canonical_model_name(requested)
            match = next((row for row in local_rows if canonical_model_name(row.name) == wanted), None)
        if match is None:
            raise ModelSelectionError(
                422,
                "model_not_in_catalog",
                "Model is not listed in the configured AI server's catalog.",
            )
        chosen = match.name
    else:  # pragma: no cover - pydantic Literal blocks this at the route
        raise ModelSelectionError(422, "invalid_provider", "Unknown provider.")

    set_llm_desk_choice(db, provider=provider, model=chosen)
    db.commit()
    return build_models_envelope(db, settings, refresh=refresh)


# ---------------------------------------------------------------------------
# Runtime + warmup (selected model, not only env LLM_MODEL)
# ---------------------------------------------------------------------------


def _target_for(settings: Settings, db: Session | None, target: LlmTarget | None) -> LlmTarget:
    if target is not None:
        return target
    if db is not None:
        return resolve_llm_target(db, settings)
    return env_local_target(settings)


def get_local_runtime(
    settings: Settings,
    *,
    db: Session | None = None,
    target: LlmTarget | None = None,
    http_client: httpx.Client | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """Return reachability, cache state, and hardware hints for the desk's active target.

    ``llm_model`` is the selected model (DB choice over env), or "" when the
    active provider is not configured.
    """
    active = _target_for(settings, db, target)
    configured = active.configured
    timeout_val = _format_timeout(settings.llm_timeout_seconds)
    tags_cached = False
    warmup_recommended = False
    ollama_detected = False

    if not configured:
        reachable = False
    elif active.is_zdr:
        reachable = check_zdr_reachable(active, http_client=http_client, now=now)
    else:
        origin = derive_ollama_origin(active.base_url)
        probe = probe_ollama_tags(origin, http_client=http_client, now=now)
        if probe.models is not None:
            ollama_detected = True
            reachable, tags_cached = True, probe.cached
            with _cache_lock:
                warmup_recommended = (origin, active.model) not in _warm_models
        else:
            entry = probe_openai_models(active, http_client=http_client, now=now)
            reachable = True if entry is not None else None

    return {
        "provider": active.provider,
        "llm_configured": configured,
        "llm_reachable": reachable,
        "llm_model": active.model if configured else "",
        "llm_timeout_seconds": timeout_val,
        "warmup_recommended": warmup_recommended,
        "ollama_detected": ollama_detected,
        "cache": {
            "ollama_tags_cached": tags_cached,
            "ttl_seconds": TAGS_CACHE_TTL_SECONDS,
        },
        "hardware": dict(HARDWARE_HINT),
    }


def _ns_to_ms(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value < 0:
        return None
    return int(value / 1_000_000)


def _warmup_timings(response: httpx.Response) -> dict[str, int]:
    """Copy Ollama duration fields only. Never the generate text."""
    try:
        body = response.json()
    except ValueError:
        return {}
    if not isinstance(body, dict):
        return {}
    out: dict[str, int] = {}
    load_ms = _ns_to_ms(body.get("load_duration"))
    total_ms = _ns_to_ms(body.get("total_duration"))
    eval_count = body.get("eval_count")
    if load_ms is not None:
        out["load_duration_ms"] = load_ms
    if total_ms is not None:
        out["total_duration_ms"] = total_ms
    if isinstance(eval_count, int) and not isinstance(eval_count, bool) and eval_count >= 0:
        out["eval_count"] = eval_count
    return out


def warmup_local_llm(
    settings: Settings,
    *,
    db: Session | None = None,
    target: LlmTarget | None = None,
    http_client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Preload the selected Ollama model with a minimal non-PHI generate request.

    Servers without an Ollama tags response have no applicable warmup.
    """
    active = _target_for(settings, db, target)
    if active.is_zdr:
        if not active.configured:
            raise LocalLlmNotConfiguredError("ZDR provider is not configured.")
        return {"ok": True, "llm_model": active.model, "warm": True}

    if not active.configured:
        raise LocalLlmNotConfiguredError("Local LLM is not configured.")

    origin = derive_ollama_origin(active.base_url)
    model = active.model
    if probe_ollama_tags(origin, http_client=http_client).models is None:
        return {"ok": True, "llm_model": model, "warm": False}

    generate_url = f"{origin}/api/generate"
    payload = {"model": model, "prompt": "ok", "stream": False}

    try:
        if http_client is not None:
            response = http_client.post(
                generate_url,
                json=payload,
                timeout=settings.llm_timeout_seconds,
            )
        else:
            with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                response = client.post(generate_url, json=payload)
    except httpx.HTTPError as exc:
        logger.warning("Local Ollama warmup failed for %s: %s", origin, type(exc).__name__)
        return {
            "ok": False,
            "llm_model": model,
            "warm": False,
            "error": "unreachable",
        }

    if 200 <= response.status_code < 300:
        with _cache_lock:
            _warm_models.add((origin, model))
        timings = _warmup_timings(response)
        return {
            "ok": True,
            "llm_model": model,
            "warm": True,
            **timings,
        }

    logger.warning(
        "Local Ollama warmup returned HTTP %s for %s",
        response.status_code,
        origin,
    )
    error_code = "unreachable" if response.status_code >= 500 else f"http_{response.status_code}"
    return {
        "ok": False,
        "llm_model": model,
        "warm": False,
        "error": error_code,
    }
