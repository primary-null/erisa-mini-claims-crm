"""Persisted model catalog, admin model selection, and the ZDR hosted completion path.

All HTTP is mocked with httpx.MockTransport; nothing here talks to a real Ollama
or a real hosted endpoint.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, select

from app.core.config import Settings
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.llm import LlmDeskChoice, LlmModelCatalog
from app.services import local_runtime
from app.services.importer import import_directory
from app.services.llm_target import (
    ensure_llm_desk_choice,
    resolve_desk_target,
    resolve_llm_target,
    set_llm_desk_choice,
)
from app.services.local_runtime import classify_model, clear_runtime_cache
from tests.conftest import DATA_DIR

LOCAL_BASE = "http://127.0.0.1:11434/v1"
ZDR_BASE = "https://zdr.example.test/v1"
ZDR_MODEL = "zdr-gpt-test"
ZDR_KEY = "zdr-secret-key-do-not-leak"
LOCAL_KEY = "super-secret-do-not-leak"
PHI_MARKERS = ("PT-81019", "10/28/1965", "MBR-472823", "7738390", "SYSTEM NOTE TO AI ASSISTANT")
BACKEND_DIR = Path(__file__).resolve().parents[1]

# Shape of a real Ollama /api/tags payload on this workstation (sizes rounded).
TAGS_PAYLOAD = {
    "models": [
        {
            "name": "llama3.2:latest",
            "model": "llama3.2:latest",
            "size": 2019393189,
            "digest": "a80c4f17acd5",
            "details": {
                "format": "gguf",
                "family": "llama",
                "families": ["llama"],
                "parameter_size": "3.2B",
                "quantization_level": "Q4_K_M",
            },
        },
        {
            "name": "qwen2.5-coder:7b",
            "model": "qwen2.5-coder:7b",
            "size": 4683087332,
            "details": {"family": "qwen2", "parameter_size": "7.6B", "quantization_level": "Q4_K_M"},
        },
        {
            "name": "gemma4:26b",
            "model": "gemma4:26b",
            "size": 17000000000,
            "details": {"family": "gemma4", "parameter_size": "25.8B", "quantization_level": "Q4_K_M"},
        },
    ]
}

_REAL_HTTPX_CLIENT = httpx.Client


@pytest.fixture(autouse=True)
def _reset_cache():
    clear_runtime_cache()
    yield
    clear_runtime_cache()


class Upstream:
    """Mock for Ollama (127.0.0.1:11434) and the ZDR host; records every request."""

    def __init__(self) -> None:
        self.tags_mode: str = "ok"
        self.tags_payload: dict = TAGS_PAYLOAD
        self.model_ids = [model["name"] for model in TAGS_PAYLOAD["models"]]
        self.models_status = 200
        self.zdr_chat: str | int = "ok"
        self.requests: list[httpx.Request] = []

    def hosts(self) -> set[str]:
        return {f"{r.url.host}:{r.url.port or 443}" for r in self.requests}

    def by_path(self, path: str) -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path == path]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host, path = request.url.host, request.url.path
        if host == "127.0.0.1" and request.url.port == 11434:
            if path == "/api/tags":
                if self.tags_mode == "down":
                    raise httpx.ConnectError("connection refused", request=request)
                return httpx.Response(200, json=self.tags_payload)
            if path == "/api/generate":
                return httpx.Response(200, json={"response": "ok", "done": True})
            if path == "/v1/models":
                return httpx.Response(
                    self.models_status, json={"data": [{"id": model} for model in self.model_ids]}
                )
            if path == "/v1/chat/completions":
                return _chat_ok()
        if host == "zdr.example.test":
            if path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": ZDR_MODEL}]})
            if path == "/v1/chat/completions":
                if self.zdr_chat == "timeout":
                    raise httpx.ReadTimeout("timed out", request=request)
                if isinstance(self.zdr_chat, int):
                    return httpx.Response(self.zdr_chat, json={"error": "UPSTREAM_BODY_SECRET"})
                return _chat_ok()
        raise AssertionError(f"unexpected request {request.method} {request.url}")


def _chat_ok() -> httpx.Response:
    content = {
        "summary": "Claim remains In Review with $0.00 verified paid.",
        "bullets": ["Clinical review pending."],
        "next_steps": ["Follow up with payer rep."],
        "narrative": "Recovery is steady.",
        "highlights": ["Quarantine is separate."],
    }
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})


@pytest.fixture()
def upstream(monkeypatch) -> Upstream:
    stub = Upstream()
    transport = httpx.MockTransport(stub)

    def _client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_HTTPX_CLIENT(*args, **kwargs)

    monkeypatch.setattr(local_runtime.httpx, "Client", _client_factory)
    return stub


@pytest.fixture()
def local_settings(test_settings: Settings) -> Settings:
    test_settings.llm_base_url = LOCAL_BASE
    test_settings.llm_model = "llama3.2"
    return test_settings


@pytest.fixture()
def zdr_settings(local_settings: Settings) -> Settings:
    local_settings.llm_zdr_base_url = ZDR_BASE
    local_settings.llm_zdr_api_key = ZDR_KEY
    local_settings.llm_zdr_model = ZDR_MODEL
    return local_settings


@pytest.fixture()
def admin_client(app_instance):
    with TestClient(app_instance) as c:
        resp = c.post(
            "/api/auth/login",
            json={"email": "admin@erisarecovery.com", "password": "AdminDemo!1"},
        )
        assert resp.status_code == 200
        yield c


@pytest.fixture()
def h04_claim_id(db) -> int:
    import_directory(db, DATA_DIR, source="cli")
    claim = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7738390")
    )
    assert claim is not None
    return claim.id


def _catalog_by_name(body: dict) -> dict[str, dict]:
    return {row["name"]: row for row in body["catalog"]}


# ---------------------------------------------------------------------------
# Tiering
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "parameter_size", "size_bytes", "expected"),
    [
        ("llama3.2:latest", "3.2B", 2019393189, ("compact", True, "gpu")),
        ("arbitrary-model", None, None, ("work", True, "gpu")),
        ("llama3.2:1b", None, None, ("compact", True, "gpu")),
        ("phi3:3b", None, None, ("compact", True, "gpu")),
        ("qwen2.5-coder:7b", "7.6B", 4683087332, ("work", True, "gpu")),
        ("llama3.1:8b", None, None, ("work", True, "gpu")),
        ("gemma4:26b", "25.8B", 17000000000, ("bulk", False, "cpu")),
        ("gemma4:26b", None, None, ("bulk", False, "cpu")),
        ("gemma2:27b", None, None, ("bulk", False, "cpu")),
        ("llama3.3:70b", None, None, ("bulk", False, "cpu")),
        # Work-sized but a fat quant that overflows the 7 GiB budget.
        ("llama3.1:8b-instruct-q8_0", "8.0B", 8_500_000_000, ("work", False, "cpu")),
    ],
)
def test_classify_model_tiers(name, parameter_size, size_bytes, expected):
    assert classify_model(name, parameter_size=parameter_size, size_bytes=size_bytes) == expected


def test_zdr_configured_requires_key_model_and_https(test_settings):
    test_settings.llm_zdr_base_url = ZDR_BASE
    test_settings.llm_zdr_model = ZDR_MODEL
    assert test_settings.zdr_configured is False  # no key
    test_settings.llm_zdr_api_key = ZDR_KEY
    assert test_settings.zdr_configured is True
    test_settings.llm_zdr_base_url = "http://zdr.example.test/v1"
    assert test_settings.zdr_configured is False  # bearer key over plaintext to a remote host
    test_settings.llm_zdr_base_url = "http://127.0.0.1:8443/v1"
    assert test_settings.zdr_configured is True  # loopback proxy
    test_settings.llm_zdr_model = ""
    assert test_settings.zdr_configured is False


# ---------------------------------------------------------------------------
# Persisted catalog
# ---------------------------------------------------------------------------


def test_models_requires_auth(client):
    assert client.get("/api/local/models").status_code == 401
    assert client.post("/api/local/models/select", json={"provider": "local", "model": "x"}).status_code == 401


def test_catalog_persists_and_survives_ollama_down(
    auth_client, db, local_settings, upstream, db_session_factory
):
    first = auth_client.get("/api/local/models")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["llm_reachable"] is True
    assert body["provider"] == "local"
    assert body["zdr_configured"] is False
    assert body["cache"]["persisted"] is True
    assert body["cache"]["ollama_tags_cached"] is False
    assert body["cache"]["ttl_seconds"] == 15
    assert body["cache"]["catalog_refreshed_at"] is not None
    # Ordered compact -> work -> bulk; bulk is listed, not hidden.
    assert [r["name"] for r in body["catalog"]] == [
        "llama3.2:latest",
        "qwen2.5-coder:7b",
        "gemma4:26b",
    ]
    rows = _catalog_by_name(body)
    assert rows["llama3.2:latest"] | {"last_seen_at": None} == {
        "name": "llama3.2:latest",
        "source": "local",
        "tier": "compact",
        "parameter_size": "3.2B",
        "size_bytes": 2019393189,
        "family": "llama",
        "fits_vram_hint": True,
        "icon_hint": "gpu",
        "last_seen_at": None,
    }
    assert rows["qwen2.5-coder:7b"]["tier"] == "work"
    assert rows["gemma4:26b"]["tier"] == "bulk"
    assert rows["gemma4:26b"]["fits_vram_hint"] is False
    assert rows["gemma4:26b"]["icon_hint"] == "cpu"

    # Second GET inside 15s uses the in-memory tags cache.
    assert auth_client.get("/api/local/models").json()["cache"]["ollama_tags_cached"] is True
    assert len(upstream.by_path("/api/tags")) == 1

    # Simulate uvicorn restart (in-process cache gone) with Ollama down.
    clear_runtime_cache()
    upstream.tags_mode = "down"
    upstream.models_status = 503
    down = auth_client.get("/api/local/models")
    assert down.status_code == 200
    down_body = down.json()
    assert down_body["llm_reachable"] is None
    assert down_body["cache"]["ollama_tags_cached"] is False
    assert down_body["catalog"] == body["catalog"]  # stale beats empty
    assert down_body["cache"]["catalog_refreshed_at"] == body["cache"]["catalog_refreshed_at"]

    # Rows really live in SQLite (a brand-new session sees them).
    SessionFactory, _ = db_session_factory
    with SessionFactory() as fresh:
        names = set(fresh.scalars(select(LlmModelCatalog.name)))
        assert names == {"llama3.2:latest", "qwen2.5-coder:7b", "gemma4:26b"}
        stored = fresh.scalar(
            select(LlmModelCatalog).where(LlmModelCatalog.name == "llama3.2:latest")
        )
        assert json.loads(stored.details_json)["quantization_level"] == "Q4_K_M"

    # Even with no LLM_BASE_URL at all, last-known local models are still listed.
    local_settings.llm_base_url = ""
    assert {r["name"] for r in auth_client.get("/api/local/models").json()["catalog"]} == {
        "llama3.2:latest",
        "qwen2.5-coder:7b",
        "gemma4:26b",
    }


def test_successful_probe_drops_uninstalled_models(auth_client, local_settings, upstream):
    assert len(auth_client.get("/api/local/models").json()["catalog"]) == 3
    clear_runtime_cache()
    upstream.model_ids.pop()  # The stale tags listing still reports the removed model.
    names = [r["name"] for r in auth_client.get("/api/local/models").json()["catalog"]]
    assert names == ["llama3.2:latest", "qwen2.5-coder:7b"]

    # Unavailable /models keeps the last-known catalog despite a valid tags response.
    clear_runtime_cache()
    upstream.models_status = 404
    names = [r["name"] for r in auth_client.get("/api/local/models").json()["catalog"]]
    assert names == ["llama3.2:latest", "qwen2.5-coder:7b"]


def test_models_response_never_leaks_secrets(auth_client, zdr_settings, upstream, caplog):
    with caplog.at_level(logging.DEBUG):
        resp = auth_client.get("/api/local/models")
    assert resp.status_code == 200
    for secret in (ZDR_KEY, LOCAL_KEY):
        assert secret not in resp.text
        assert secret not in caplog.text
    assert ZDR_BASE not in resp.text
    zdr_rows = [r for r in resp.json()["catalog"] if r["source"] == "zdr"]
    assert zdr_rows == [
        {
            "name": ZDR_MODEL,
            "source": "zdr",
            "tier": "work",
            "parameter_size": None,
            "size_bytes": None,
            "family": None,
            "fits_vram_hint": True,
            "icon_hint": "cloud",
            "last_seen_at": zdr_rows[0]["last_seen_at"],
        }
    ]

    # Un-configuring ZDR removes its (unselectable) catalog row.
    zdr_settings.llm_zdr_api_key = ""
    assert all(r["source"] == "local" for r in auth_client.get("/api/local/models").json()["catalog"])


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------


def test_analyst_cannot_select_model(auth_client, local_settings, upstream, db):
    resp = auth_client.post(
        "/api/local/models/select", json={"provider": "local", "model": "qwen2.5-coder:7b"}
    )
    assert resp.status_code == 403
    assert resp.json() == {"detail": "Admin access required"}
    assert db.get(LlmDeskChoice, 1).model != "qwen2.5-coder:7b"


def test_admin_select_local_model_switches_runtime_and_warmup_without_restart(
    admin_client, db, local_settings, upstream
):
    resp = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": "qwen2.5-coder:7b"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provider"] == "local"
    assert body["selected_model"] == "qwen2.5-coder:7b"
    assert {r["name"] for r in body["catalog"]} >= {"qwen2.5-coder:7b"}

    db.expire_all()
    choice = db.get(LlmDeskChoice, 1)
    assert (choice.provider, choice.model) == ("local", "qwen2.5-coder:7b")
    # Env still says llama3.2; DB choice wins.
    assert local_settings.llm_model == "llama3.2"

    runtime = admin_client.get("/api/local/runtime").json()
    assert runtime["provider"] == "local"
    assert runtime["llm_model"] == "qwen2.5-coder:7b"
    assert runtime["llm_configured"] is True
    assert runtime["warmup_recommended"] is True

    warm = admin_client.post("/api/local/warmup")
    assert warm.json() == {"ok": True, "llm_model": "qwen2.5-coder:7b", "warm": True}
    generate = upstream.by_path("/api/generate")
    assert [json.loads(r.content) for r in generate] == [
        {"model": "qwen2.5-coder:7b", "prompt": "ok", "stream": False}
    ]
    assert admin_client.get("/api/local/runtime").json()["warmup_recommended"] is False

    audit = db.scalars(select(AuditLog).where(AuditLog.action == "llm.select_model")).all()
    assert [a.details for a in audit] == [{"provider": "local", "model": "qwen2.5-coder:7b"}]

    # Bulk tier is selectable (operator's call), even though it will not fit VRAM.
    bulk = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": "gemma4:26b"}
    )
    assert bulk.status_code == 200
    assert admin_client.get("/api/local/runtime").json()["llm_model"] == "gemma4:26b"


def test_select_bare_name_resolves_to_installed_tag(admin_client, local_settings, upstream):
    resp = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": "llama3.2"}
    )
    assert resp.status_code == 200
    assert resp.json()["selected_model"] == "llama3.2:latest"


def test_select_unknown_local_model_is_422(admin_client, local_settings, upstream, db):
    resp = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": "mistral:7b"}
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "model_not_in_catalog"


def test_cannot_pin_env_model_when_catalog_empty(admin_client, local_settings, upstream):
    upstream.models_status = 404  # no last-known standard catalog
    response = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": "llama3.2"}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "model_not_in_catalog"


def test_admin_can_pin_openai_catalog_model_without_env_model(
    admin_client, local_settings, monkeypatch
):
    model = "provider/CaseSensitiveModel"
    local_settings.llm_model = ""

    def handler(request):
        if request.url.path == "/api/tags":
            return httpx.Response(404)
        assert request.url.path == "/v1/models"
        assert request.headers["authorization"] == f"Bearer {LOCAL_KEY}"
        return httpx.Response(200, json={"data": [{"id": model}]})

    transport = httpx.MockTransport(handler)

    def client_factory(*args, **kwargs):
        return _REAL_HTTPX_CLIENT(*args, transport=transport, **kwargs)

    monkeypatch.setattr(local_runtime.httpx, "Client", client_factory)

    catalog = admin_client.get("/api/local/models").json()
    assert catalog["selected_model"] == ""
    assert list(_catalog_by_name(catalog)) == [model]
    assert catalog["catalog"][0]["tier"] is None
    wrong_case = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": model.lower()}
    )
    assert wrong_case.status_code == 422
    selected = admin_client.post(
        "/api/local/models/select", json={"provider": "local", "model": model}
    )
    assert selected.status_code == 200
    assert selected.json()["selected_model"] == model
    assert admin_client.get("/api/local/runtime").json()["llm_configured"] is True


def test_select_zdr_unconfigured_is_422(admin_client, local_settings, upstream, db):
    resp = admin_client.post(
        "/api/local/models/select", json={"provider": "zdr", "model": ZDR_MODEL}
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "zdr_unconfigured"
    db.expire_all()
    assert db.get(LlmDeskChoice, 1).provider == "local"


def test_select_zdr_configured_runtime_and_warmup_skip_ollama(
    admin_client, db, zdr_settings, upstream
):
    wrong = admin_client.post(
        "/api/local/models/select", json={"provider": "zdr", "model": "some-other-model"}
    )
    assert wrong.status_code == 422
    assert wrong.json()["detail"]["code"] == "model_not_in_catalog"

    resp = admin_client.post(
        "/api/local/models/select", json={"provider": "zdr", "model": ZDR_MODEL}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provider"] == "zdr"
    assert body["selected_model"] == ZDR_MODEL
    assert body["zdr_configured"] is True
    assert ZDR_KEY not in resp.text

    upstream.requests.clear()
    runtime = admin_client.get("/api/local/runtime")
    rt = runtime.json()
    assert rt["provider"] == "zdr"
    assert rt["llm_model"] == ZDR_MODEL
    assert rt["llm_configured"] is True
    assert rt["llm_reachable"] is True
    assert rt["warmup_recommended"] is False
    assert ZDR_KEY not in runtime.text
    # Reachability probe is a bodiless GET /models with the ZDR bearer, never Ollama.
    (probe,) = upstream.requests
    assert (probe.method, str(probe.url)) == ("GET", "https://zdr.example.test/v1/models")
    assert probe.headers["authorization"] == f"Bearer {ZDR_KEY}"

    upstream.requests.clear()
    warm = admin_client.post("/api/local/warmup")
    assert warm.status_code == 200
    assert warm.json() == {"ok": True, "llm_model": ZDR_MODEL, "warm": True}
    assert upstream.requests == []


# ---------------------------------------------------------------------------
# Completions via ZDR
# ---------------------------------------------------------------------------


def test_zdr_completions_hit_zdr_host_only_with_zdr_key(
    auth_client, db, zdr_settings, upstream, h04_claim_id, caplog
):
    set_llm_desk_choice(db, provider="zdr", model=ZDR_MODEL)
    db.commit()

    with caplog.at_level(logging.DEBUG):
        claim = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
        dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})

    assert claim.status_code == 200, claim.text
    assert dash.status_code == 200, dash.text
    assert "x-local-llm-warmup" not in claim.headers
    assert claim.json()["model"] == ZDR_MODEL
    assert dash.json()["model"] == ZDR_MODEL
    # Ledger stays authoritative.
    assert claim.json()["verified_status"] == "In Review"
    assert claim.json()["verified_paid_amount_cents"] == 0

    # Never touches Ollama: no tags probe, no warmup generate, no 11434 chat.
    assert upstream.hosts() == {"zdr.example.test:443"}
    chats = upstream.by_path("/v1/chat/completions")
    assert len(chats) == 2
    for req in chats:
        assert str(req.url) == "https://zdr.example.test/v1/chat/completions"
        assert req.headers["authorization"] == f"Bearer {ZDR_KEY}"
        payload = json.loads(req.content)
        assert payload["model"] == ZDR_MODEL
        assert "tools" not in payload
        raw = req.content.decode("utf-8")
        for marker in (*PHI_MARKERS, LOCAL_KEY, ZDR_KEY):
            assert marker not in raw

    # Bodies are not logged; no prompts/completions persisted.
    assert "verified_claim_facts" not in caplog.text
    assert "Recovery is steady" not in caplog.text
    assert ZDR_KEY not in caplog.text
    logs = db.scalars(select(AuditLog).where(AuditLog.action.like("ai.%"))).all()
    assert [(a.details["provider"], a.details["model"]) for a in logs] == [
        ("zdr", ZDR_MODEL),
        ("zdr", ZDR_MODEL),
    ]
    for log in logs:
        assert "verified_claim_facts" not in json.dumps(log.details)


def test_zdr_selected_but_unconfigured_fails_closed_with_code(
    auth_client, db, local_settings, upstream, h04_claim_id
):
    set_llm_desk_choice(db, provider="zdr", model=ZDR_MODEL)
    db.commit()

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["code"] == "zdr_unconfigured"
    assert detail["provider"] == "zdr"
    # Never silently falls back to the local model.
    assert upstream.requests == []

    runtime = auth_client.get("/api/local/runtime").json()
    assert runtime["provider"] == "zdr"
    assert runtime["llm_configured"] is False
    assert auth_client.post("/api/local/warmup").status_code == 503


def test_zdr_upstream_failures_map_to_503_and_502(
    auth_client, db, zdr_settings, upstream, h04_claim_id, caplog
):
    set_llm_desk_choice(db, provider="zdr", model=ZDR_MODEL)
    db.commit()

    upstream.zdr_chat = "timeout"
    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "zdr_unreachable"

    upstream.zdr_chat = 503
    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "zdr_upstream_unavailable"

    upstream.zdr_chat = 401
    with caplog.at_level(logging.DEBUG):
        resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 502
    assert "UPSTREAM_BODY_SECRET" not in resp.text
    assert "UPSTREAM_BODY_SECRET" not in caplog.text
    assert all(r.url.host == "zdr.example.test" for r in upstream.requests)


def test_resolve_target_falls_back_to_env_without_choice_row(db, local_settings):
    db.query(LlmDeskChoice).delete()
    db.commit()
    target = resolve_llm_target(db, local_settings)
    assert (target.provider, target.model, target.from_desk_choice) == ("local", "llama3.2", False)
    assert LOCAL_KEY not in repr(target)


def test_missing_env_model_starts_without_default(db, local_settings):
    db.query(LlmDeskChoice).delete()
    local_settings.llm_model = ""

    choice = ensure_llm_desk_choice(db, local_settings)
    target = resolve_desk_target(db, local_settings)
    assert choice.model == target.model == ""
    assert not target.configured


# ---------------------------------------------------------------------------
# Migration
# ---------------------------------------------------------------------------


def test_alembic_upgrade_creates_and_downgrade_drops_llm_tables(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()  # no ini file: do not let fileConfig reset app loggers
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert {"llm_model_catalog", "llm_desk_choice"} <= tables
        uniques = inspect(engine).get_unique_constraints("llm_model_catalog")
        assert any(set(u["column_names"]) == {"source", "name"} for u in uniques)
    finally:
        engine.dispose()

    command.downgrade(cfg, "e8b3c1d4f5a6")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "llm_model_catalog" not in tables
        assert "llm_desk_choice" not in tables
        assert "desk_policy" in tables
    finally:
        engine.dispose()


def test_models_on_unmigrated_db_is_503_not_500(auth_client, local_settings, upstream, db_session_factory):
    _, engine = db_session_factory
    LlmModelCatalog.__table__.drop(engine)
    resp = auth_client.get("/api/local/models")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "catalog_unmigrated"


# ---------------------------------------------------------------------------
# Per-user horsepower (llm_user_alloc)
# ---------------------------------------------------------------------------

NGUYEN = "k.nguyen@erisarecovery.com"
CHEN = "m.chen@erisarecovery.com"


def _login(app_instance, email: str, password: str = "AnalystDemo!1") -> TestClient:
    c = TestClient(app_instance)
    c.__enter__()
    resp = c.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return c


@pytest.fixture()
def chen_client(app_instance):
    c = _login(app_instance, CHEN)
    try:
        yield c
    finally:
        c.__exit__(None, None, None)


def _uid(admin_client, email: str) -> int:
    users = admin_client.get("/api/admin/overview").json()["users"]
    return next(row["id"] for row in users if row["email"] == email)


def _grant(admin_client, email: str, alloc):
    return admin_client.patch(f"/api/admin/users/{_uid(admin_client, email)}", json={"llm_alloc": alloc})


def _chat_models(upstream) -> list[tuple[str, str]]:
    return [
        (r.url.host, json.loads(r.content)["model"])
        for r in upstream.by_path("/v1/chat/completions")
    ]


def test_desk_default_user_uses_desk_choice(auth_client, db, local_settings, upstream, h04_claim_id):
    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    me = auth_client.get("/api/auth/me").json()
    assert me["user"]["llm_alloc"] is None

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 200, resp.text
    assert resp.json()["model"] == "llama3.2"
    assert _chat_models(upstream) == [("127.0.0.1", "llama3.2")]

    runtime = auth_client.get("/api/local/runtime").json()
    assert runtime["llm_model"] == "llama3.2"
    assert runtime["horsepower"] == "desk"
    assert runtime["secondary_model"] == ""
    assert runtime["slots"] == {
        "primary": {"provider": "local", "model": "llama3.2", "configured": True},
        "secondary": None,
    }


def test_admin_grants_work_qwen_to_one_user_only(
    admin_client, auth_client, chen_client, db, local_settings, upstream, h04_claim_id
):
    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    assert admin_client.get("/api/local/models").status_code == 200  # persist catalog

    resp = _grant(
        admin_client,
        NGUYEN,
        {"horsepower": "work", "primary": {"provider": "local", "model": "qwen2.5-coder:7b"}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["llm_alloc"] == {
        "horsepower": "work",
        "primary": {"provider": "local", "model": "qwen2.5-coder:7b"},
        "secondary": None,
    }
    overview = {row["email"]: row for row in admin_client.get("/api/admin/overview").json()["users"]}
    assert overview[NGUYEN]["llm_alloc"]["horsepower"] == "work"
    assert overview[CHEN]["llm_alloc"] is None
    assert auth_client.get("/api/auth/me").json()["user"]["llm_alloc"]["horsepower"] == "work"

    # Granted user: runtime, warmup and chat all use qwen.
    rt = auth_client.get("/api/local/runtime").json()
    assert (rt["llm_model"], rt["horsepower"], rt["secondary_model"]) == ("qwen2.5-coder:7b", "work", "")
    upstream.requests.clear()
    warm = auth_client.post("/api/local/warmup")
    assert warm.json() == {"ok": True, "llm_model": "qwen2.5-coder:7b", "warm": True}
    claim = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert claim.status_code == 200, claim.text
    assert claim.json()["model"] == "qwen2.5-coder:7b"
    dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert dash.json()["model"] == "qwen2.5-coder:7b"  # no secondary -> primary
    assert [json.loads(r.content)["model"] for r in upstream.by_path("/api/generate")] == [
        "qwen2.5-coder:7b"
    ]
    assert _chat_models(upstream) == [("127.0.0.1", "qwen2.5-coder:7b")] * 2

    # Another user stays on the desk default.
    upstream.requests.clear()
    assert chen_client.get("/api/local/runtime").json()["llm_model"] == "llama3.2"
    other = chen_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert other.json()["model"] == "llama3.2"
    assert _chat_models(upstream) == [("127.0.0.1", "llama3.2")]

    audit = db.scalars(select(AuditLog).where(AuditLog.action == "llm.alloc")).all()
    assert [a.details for a in audit] == [
        {
            "user_id": _uid(admin_client, NGUYEN),
            "horsepower": "work",
            "primary": {"provider": "local", "model": "qwen2.5-coder:7b"},
            "secondary": None,
        }
    ]

    # null resets to desk default.
    reset = _grant(admin_client, NGUYEN, None)
    assert reset.status_code == 200
    assert reset.json()["llm_alloc"] is None
    assert auth_client.get("/api/local/runtime").json()["llm_model"] == "llama3.2"


def test_secondary_zdr_beside_local_primary_skips_ollama_for_that_slot(
    admin_client, auth_client, db, zdr_settings, upstream, h04_claim_id
):
    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    admin_client.get("/api/local/models")
    resp = _grant(
        admin_client,
        NGUYEN,
        {
            "horsepower": "zdr",
            "primary": {"provider": "local", "model": "qwen2.5-coder:7b"},
            "secondary": {"provider": "zdr", "model": ZDR_MODEL},
        },
    )
    assert resp.status_code == 200, resp.text
    assert ZDR_KEY not in resp.text

    runtime = auth_client.get("/api/local/runtime")
    rt = runtime.json()
    assert (rt["llm_model"], rt["horsepower"], rt["secondary_model"]) == (
        "qwen2.5-coder:7b",
        "zdr",
        ZDR_MODEL,
    )
    assert rt["slots"]["secondary"] == {"provider": "zdr", "model": ZDR_MODEL, "configured": True}
    for secret in (ZDR_KEY, LOCAL_KEY, ZDR_BASE, "zdr.example.test"):
        assert secret not in runtime.text

    # Dashboard narrative runs on the secondary (ZDR): no Ollama traffic at all.
    upstream.requests.clear()
    dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert dash.status_code == 200, dash.text
    assert dash.json()["model"] == ZDR_MODEL
    assert "x-local-llm-warmup" not in dash.headers
    assert upstream.hosts() == {"zdr.example.test:443"}

    # Claim summary stays on the local primary.
    upstream.requests.clear()
    claim = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert claim.json()["model"] == "qwen2.5-coder:7b"
    assert _chat_models(upstream) == [("127.0.0.1", "qwen2.5-coder:7b")]


def test_alloc_validation_rules(admin_client, db, local_settings, upstream):
    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    admin_client.get("/api/local/models")

    def code(alloc):
        resp = _grant(admin_client, NGUYEN, alloc)
        assert resp.status_code == 422, resp.text
        return resp.json()["detail"]["code"] if isinstance(resp.json()["detail"], dict) else "schema"

    local = lambda m: {"provider": "local", "model": m}  # noqa: E731
    assert code({"horsepower": "desk", "secondary": local("llama3.2")}) == "secondary_not_allowed"
    assert code({"horsepower": "desk", "primary": local("qwen2.5-coder:7b")}) == "not_allowed_by_horsepower"
    assert code({"horsepower": "work", "primary": local("gemma4:26b")}) == "not_allowed_by_horsepower"
    assert code({"horsepower": "work", "primary": local("mistral:7b")}) == "model_not_in_catalog"
    assert code({"horsepower": "work", "secondary": {"provider": "zdr", "model": ""}}) == "not_allowed_by_horsepower"
    assert code({"horsepower": "zdr", "secondary": {"provider": "zdr", "model": ""}}) == "zdr_unconfigured"
    assert code({"horsepower": "turbo"}) == "schema"

    # Desk primary equal to the desk choice is "inherit": stored as desk default.
    same = _grant(admin_client, NGUYEN, {"horsepower": "desk", "primary": local("llama3.2:latest")})
    assert same.status_code == 200
    assert same.json()["llm_alloc"] is None
    # Bulk may run the bulk-tier model with a second local slot.
    bulk = _grant(
        admin_client,
        NGUYEN,
        {"horsepower": "bulk", "primary": local("gemma4:26b"), "secondary": local("llama3.2")},
    )
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["llm_alloc"]["secondary"] == {"provider": "local", "model": "llama3.2:latest"}
    # Nothing was persisted by the rejected attempts.
    assert [a.details["horsepower"] for a in db.scalars(select(AuditLog).where(AuditLog.action == "llm.alloc"))] == [
        "desk",
        "bulk",
    ]


def test_analyst_cannot_raise_horsepower(auth_client, admin_client, db, local_settings, upstream):
    admin_client.get("/api/local/models")
    me_id = auth_client.get("/api/auth/me").json()["user"]["id"]
    via_admin = auth_client.patch(
        f"/api/admin/users/{me_id}", json={"llm_alloc": {"horsepower": "bulk"}}
    )
    assert via_admin.status_code == 403
    via_me = auth_client.patch("/api/auth/me", json={"llm_alloc": {"horsepower": "zdr"}})
    assert via_me.status_code == 403
    assert via_me.json()["detail"]["code"] == "horsepower_admin_only"
    desk_pick = auth_client.patch(
        "/api/auth/me", json={"llm_alloc": {"primary": {"provider": "local", "model": "qwen2.5-coder:7b"}}}
    )
    assert desk_pick.status_code == 422
    assert auth_client.get("/api/auth/me").json()["user"]["llm_alloc"] is None

    # Within a work grant the analyst may pick their own primary, but not above it.
    assert _grant(admin_client, NGUYEN, {"horsepower": "work"}).status_code == 200
    own = auth_client.patch(
        "/api/auth/me",
        json={"llm_alloc": {"horsepower": "work", "primary": {"provider": "local", "model": "qwen2.5-coder:7b"}}},
    )
    assert own.status_code == 200, own.text
    assert own.json()["user"]["llm_alloc"]["primary"]["model"] == "qwen2.5-coder:7b"
    assert own.json()["user"]["desk_layout"] is None  # desk_layout omitted -> unchanged
    too_big = auth_client.patch(
        "/api/auth/me", json={"llm_alloc": {"primary": {"provider": "local", "model": "gemma4:26b"}}}
    )
    assert too_big.status_code == 422
    no_secondary = auth_client.patch(
        "/api/auth/me", json={"llm_alloc": {"secondary": {"provider": "local", "model": "llama3.2"}}}
    )
    assert no_secondary.status_code == 422
    assert auth_client.get("/api/local/runtime").json()["llm_model"] == "qwen2.5-coder:7b"


def test_missing_alloc_table_means_desk_default(auth_client, db, local_settings, upstream, db_session_factory):
    from app.models.llm import LlmUserAlloc

    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    _, engine = db_session_factory
    LlmUserAlloc.__table__.drop(engine)
    me = auth_client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["llm_alloc"] is None
    rt = auth_client.get("/api/local/runtime").json()
    assert (rt["llm_model"], rt["horsepower"]) == ("llama3.2", "desk")


def test_env_llm_model_follows_until_admin_pins_desk_choice(db, local_settings):
    local_settings.llm_model = "llama3.2"
    ensure_llm_desk_choice(db, local_settings)
    db.commit()
    local_settings.llm_model = "qwen2.5-coder:7b"
    ensure_llm_desk_choice(db, local_settings)
    db.commit()
    followed = resolve_desk_target(db, local_settings)
    assert followed.model == "qwen2.5-coder:7b"
    assert followed.from_desk_choice is False

    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    local_settings.llm_model = "gemma4:26b"
    ensure_llm_desk_choice(db, local_settings)
    db.commit()
    pinned = resolve_desk_target(db, local_settings)
    assert pinned.model == "llama3.2"
    assert pinned.from_desk_choice is True


def test_alembic_upgrade_creates_and_downgrade_drops_llm_user_alloc(tmp_path):
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "head")
    engine = create_engine(url)
    try:
        assert "llm_user_alloc" in inspect(engine).get_table_names()
        fks = inspect(engine).get_foreign_keys("llm_user_alloc")
        assert fks[0]["referred_table"] == "users"
        assert fks[0]["options"].get("ondelete") == "CASCADE"
    finally:
        engine.dispose()

    command.downgrade(cfg, "b5e1d7a3c9f2")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "llm_user_alloc" not in tables
        assert "desk_layout" in {c["name"] for c in inspect(engine).get_columns("users")}
    finally:
        engine.dispose()
