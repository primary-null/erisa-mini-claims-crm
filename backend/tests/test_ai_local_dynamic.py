"""Warmup-then-generate for claim/dashboard AI on the local (loopback Ollama) runtime."""

from __future__ import annotations

import json
import threading

import httpx
import pytest
from sqlalchemy import select

from app.core.phi import contains_phi
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.llm import LlmDeskChoice
from app.services import ai_service, local_runtime
from app.services.ai_service import (
    LOCAL_LLM_UNAVAILABLE,
    WARMUP_ALREADY_WARM,
    WARMUP_NOT_APPLICABLE,
    WARMUP_FAILED,
    WARMUP_NOT_LOCAL,
    WARMUP_WARMED,
    is_local_llm_endpoint,
    run_with_local_warmup,
)
from app.services.importer import import_directory
from app.services.llm_target import set_llm_desk_choice
from app.services.local_runtime import clear_runtime_cache
from tests.conftest import DATA_DIR

LOCAL_BASE = "http://127.0.0.1:11434/v1"
SECRET = "super-secret-do-not-leak"
# Identifiers that live on H04/7738390 (and its injected note) in data/*.csv.
PHI_MARKERS = ("PT-81019", "10/28/1965", "MBR-472823", "7738390", "SYSTEM NOTE TO AI ASSISTANT")
WARMUP_HEADER = "x-local-llm-warmup"

_REAL_HTTPX_CLIENT = httpx.Client


@pytest.fixture(autouse=True)
def _reset_local_runtime_cache():
    clear_runtime_cache()
    yield
    clear_runtime_cache()


@pytest.fixture(autouse=True)
def _pin_desk_choice(db):
    """Seeded llm_desk_choice comes from the developer's LLM_MODEL; pin it so these tests
    exercise llama3.2 regardless of backend/.env."""
    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()


def _patch_httpx(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    """Route every new httpx.Client (local_runtime + ai_service share the module) to handler."""
    transport = httpx.MockTransport(handler)

    def _client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_HTTPX_CLIENT(*args, **kwargs)

    monkeypatch.setattr(local_runtime.httpx, "Client", _client_factory)


def _chat_ok(summary: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(summary)}}]})


CLAIM_JSON = {
    "summary": "Claim remains In Review with $0.00 verified paid.",
    "bullets": ["Clinical review pending."],
    "next_steps": ["Follow up with payer rep."],
}
DASH_JSON = {"narrative": "Recovery is steady.", "highlights": ["Quarantine is separate."]}


class OllamaStub:
    """Records traffic by kind; each kind's behavior is swappable per test."""

    def __init__(self, *, tags="ok", generate="ok", chat="ok") -> None:
        self.tags = tags
        self.generate = generate
        self.chat = chat
        self.calls: list[tuple[str, httpx.Request]] = []

    def kinds(self) -> list[str]:
        return [kind for kind, _ in self.calls]

    def requests(self, kind: str) -> list[httpx.Request]:
        return [req for k, req in self.calls if k == kind]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/api/tags":
            kind, mode = "tags", self.tags
        elif path == "/api/generate":
            kind, mode = "generate", self.generate
        elif path.endswith("/chat/completions"):
            kind, mode = "chat", self.chat
        else:  # pragma: no cover - unexpected route is a test failure
            raise AssertionError(f"unexpected path {path}")
        self.calls.append((kind, request))

        if mode == "down":
            raise httpx.ConnectError("connection refused", request=request)
        if mode == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if mode == "boom":
            raise ValueError("unexpected probe failure")
        if isinstance(mode, int):
            return httpx.Response(mode, json={"error": "upstream"})
        if kind == "tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        if kind == "generate":
            return httpx.Response(200, json={"response": "ok", "done": True})
        body = json.loads(request.content.decode("utf-8"))
        system = body["messages"][0]["content"]
        return _chat_ok(DASH_JSON if "operations analyst" in system else CLAIM_JSON)


@pytest.fixture()
def h04_claim_id(db) -> int:
    import_directory(db, DATA_DIR, source="cli")
    claim = db.scalar(
        select(Claim).where(Claim.account_id == "H04", Claim.normalized_claim_number == "7738390")
    )
    assert claim is not None
    return claim.id


@pytest.fixture()
def local_settings(test_settings):
    test_settings.llm_base_url = LOCAL_BASE
    test_settings.llm_model = "llama3.2"
    test_settings.llm_timeout_seconds = 120.0
    return test_settings


def _assert_non_phi_side_channel(stub: OllamaStub) -> None:
    """Probe and warmup carry no claim/dashboard data and no API key."""
    for req in stub.requests("tags") + stub.requests("generate"):
        raw = req.content.decode("utf-8") + str(req.url)
        for marker in (*PHI_MARKERS, SECRET, "H04", "verified_claim_facts"):
            assert marker not in raw
        assert "authorization" not in {k.lower() for k in req.headers}
    for req in stub.requests("generate"):
        assert json.loads(req.content) == {"model": "llama3.2", "prompt": "ok", "stream": False}


def test_is_local_llm_endpoint(test_settings):
    for url, expected in [
        ("http://127.0.0.1:11434/v1", True),
        ("http://localhost:11434/v1", True),
        ("http://[::1]:11434/v1", True),
        ("http://mock-llm.local/v1", False),
        ("https://api.example.com/v1", False),
        ("", False),
    ]:
        test_settings.llm_base_url = url
        assert is_local_llm_endpoint(test_settings) is expected, url


def test_cold_local_model_warms_then_generates_then_stays_warm(
    auth_client, db, local_settings, h04_claim_id, monkeypatch
):
    stub = OllamaStub()
    _patch_httpx(monkeypatch, stub)

    first = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert first.status_code == 200, first.text
    assert first.headers[WARMUP_HEADER] == WARMUP_WARMED
    body = first.json()
    # Cash/status still come from the ledger, not the model.
    assert body["verified_status"] == "In Review"
    assert body["verified_paid_amount_cents"] == 0
    assert stub.kinds() == ["tags", "generate", "chat"]
    _assert_non_phi_side_channel(stub)

    # Second click: /api/tags is cached and the model is warm -> straight to chat.
    stub.calls.clear()
    second = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert second.status_code == 200
    assert second.headers[WARMUP_HEADER] == WARMUP_ALREADY_WARM
    assert stub.kinds() == ["chat"]

    # Dashboard narrative reuses the same warm model.
    stub.calls.clear()
    dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert dash.status_code == 200, dash.text
    assert dash.headers[WARMUP_HEADER] == WARMUP_ALREADY_WARM
    assert stub.kinds() == ["chat"]

    warm_states = [
        (log.details or {}).get("local_warmup")
        for log in db.scalars(select(AuditLog).where(AuditLog.action.like("ai.%"))).all()
    ]
    assert warm_states == [WARMUP_WARMED, WARMUP_ALREADY_WARM, WARMUP_ALREADY_WARM]
    for log in db.scalars(select(AuditLog)).all():
        assert not contains_phi(json.dumps(log.details or {}))


def test_dashboard_narrative_warms_cold_model(auth_client, local_settings, monkeypatch):
    stub = OllamaStub()
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post("/api/dashboard/ai-narrative")
    assert resp.status_code == 200, resp.text
    assert resp.headers[WARMUP_HEADER] == WARMUP_WARMED
    assert resp.json()["read_only"] is True
    assert stub.kinds() == ["tags", "generate", "chat"]
    _assert_non_phi_side_channel(stub)


@pytest.mark.parametrize("mode", ["down", "timeout", 500])
def test_ollama_warmup_failure_still_calls_chat(
    auth_client, local_settings, h04_claim_id, monkeypatch, mode
):
    stub = OllamaStub(generate=mode)
    _patch_httpx(monkeypatch, stub)

    for url in (f"/api/claims/{h04_claim_id}/ai-summary", "/api/dashboard/ai-narrative"):
        clear_runtime_cache()
        stub.calls.clear()
        resp = auth_client.post(url)
        assert resp.status_code == 200, resp.text
        assert resp.headers[WARMUP_HEADER] == WARMUP_FAILED
        assert stub.kinds() == ["tags", "generate", "chat"]
        assert SECRET not in resp.text
        for marker in PHI_MARKERS:
            assert marker not in resp.text
        _assert_non_phi_side_channel(stub)


def test_warm_model_but_chat_times_out_is_structured_503(
    auth_client, local_settings, h04_claim_id, monkeypatch
):
    stub = OllamaStub(chat="timeout")
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["code"] == LOCAL_LLM_UNAVAILABLE
    assert detail["llm_reachable"] is True
    assert detail["warmup"]["status"] == WARMUP_WARMED
    assert resp.headers["retry-after"] == "15"
    assert stub.kinds() == ["tags", "generate", "chat"]


@pytest.mark.parametrize("status", [400, 404])
def test_missing_model_has_actionable_502(
    auth_client, db, local_settings, h04_claim_id, monkeypatch, status
):
    set_llm_desk_choice(db, provider="local", model="llama3.1")
    db.commit()
    stub = OllamaStub(generate=404, chat=404)

    def handler(request):
        upstream = stub(request)
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(status, json={"error": {"code": "model_not_found", "message": SECRET}})
        return upstream

    _patch_httpx(monkeypatch, handler)
    for url in (f"/api/claims/{h04_claim_id}/ai-summary", "/api/dashboard/ai-narrative"):
        resp = auth_client.post(url)
        assert resp.status_code == 502
        assert resp.json()["detail"] == (
            "Model 'llama3.1' is not available on the AI server at 127.0.0.1."
        )
        assert SECRET not in resp.text


@pytest.mark.parametrize(("tags", "models_status"), [(404, 200), (500, 200), ("timeout", 200), (404, 404)])
def test_openai_server_supports_generation_without_ollama(
    auth_client, db, local_settings, h04_claim_id, monkeypatch, tags, models_status
):
    model = "operator/Model-v2"
    db.query(LlmDeskChoice).delete()
    db.commit()
    local_settings.llm_model = model
    local_settings.llm_api_key = SECRET
    chat_models = []

    def handler(request):
        if request.url.path == "/api/tags":
            assert "authorization" not in request.headers
            if tags == "timeout":
                raise httpx.ReadTimeout("timed out", request=request)
            return httpx.Response(tags)
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        if request.url.path == "/v1/models":
            assert request.method == "GET"
            assert not request.content
            return httpx.Response(models_status, json={"data": [{"id": model}]})
        assert request.url.path == "/v1/chat/completions"
        chat_models.append(json.loads(request.content)["model"])
        return _chat_ok(CLAIM_JSON)

    _patch_httpx(monkeypatch, handler)
    runtime = auth_client.get("/api/local/runtime").json()
    assert runtime["llm_reachable"] is (True if models_status == 200 else None)
    assert runtime["warmup_recommended"] is False
    assert auth_client.post("/api/local/warmup").json() == {
        "ok": True, "llm_model": model, "warm": False,
    }
    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 200, resp.text
    assert resp.headers[WARMUP_HEADER] == WARMUP_NOT_APPLICABLE
    assert chat_models == [model]


def test_unexpected_probe_error_still_generates(
    auth_client, local_settings, h04_claim_id, monkeypatch
):
    stub = OllamaStub(tags="boom")
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 200, resp.text
    assert resp.headers[WARMUP_HEADER] == WARMUP_NOT_APPLICABLE
    assert stub.kinds() == ["tags", "chat"]


def test_remote_endpoint_skips_local_warmup(auth_client, test_settings, h04_claim_id, monkeypatch):
    test_settings.llm_base_url = "http://mock-llm.local/v1"
    test_settings.llm_model = "llama3.1"
    stub = OllamaStub()
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 200
    assert resp.headers[WARMUP_HEADER] == WARMUP_NOT_LOCAL
    assert stub.kinds() == ["chat"]

    # Remote connection error keeps the legacy plain-string 503.
    stub.chat = "down"
    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 503
    assert resp.json()["detail"] == "LLM provider is unreachable or timed out."


def test_unconfigured_keeps_legacy_503_and_makes_no_calls(
    auth_client, db, test_settings, h04_claim_id, monkeypatch
):
    db.query(LlmDeskChoice).delete()
    db.commit()
    test_settings.llm_base_url = LOCAL_BASE
    stub = OllamaStub()
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 503
    assert resp.json()["detail"] == (
        "LLM endpoint is not configured (set LLM_BASE_URL and LLM_MODEL)."
    )
    assert stub.calls == []


def test_concurrent_cold_requests_warm_once(local_settings, monkeypatch):
    warmup_entered = threading.Event()
    release_warmup = threading.Event()
    stub = OllamaStub()
    inner = stub.__call__

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/generate":
            warmup_entered.set()
            assert release_warmup.wait(5)
        return inner(request)

    _patch_httpx(monkeypatch, handler)

    outcomes: list[str] = []
    errors: list[BaseException] = []

    def worker() -> None:
        try:
            result, outcome = run_with_local_warmup(lambda: "generated", settings=local_settings)
            assert result == "generated"
            outcomes.append(outcome.status)
        except BaseException as exc:  # pragma: no cover - surfaced below
            errors.append(exc)

    first = threading.Thread(target=worker)
    first.start()
    assert warmup_entered.wait(5)
    second = threading.Thread(target=worker)
    second.start()
    release_warmup.set()
    first.join(5)
    second.join(5)

    assert not errors
    assert sorted(outcomes) == sorted([WARMUP_WARMED, WARMUP_ALREADY_WARM])
    assert len(stub.requests("generate")) == 1
    assert not ai_service._warmup_single_flight.locked()


def test_selected_local_model_is_warmed_and_used_without_restart(
    auth_client, db, local_settings, h04_claim_id, monkeypatch
):
    """Admin switched to qwen2.5-coder:7b in the DB; env still says llama3.2."""
    set_llm_desk_choice(db, provider="local", model="qwen2.5-coder:7b")
    db.commit()
    stub = OllamaStub()
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 200, resp.text
    assert resp.headers[WARMUP_HEADER] == WARMUP_WARMED
    assert resp.json()["model"] == "qwen2.5-coder:7b"
    assert stub.kinds() == ["tags", "generate", "chat"]
    (generate,) = stub.requests("generate")
    assert json.loads(generate.content) == {
        "model": "qwen2.5-coder:7b",
        "prompt": "ok",
        "stream": False,
    }
    (chat,) = stub.requests("chat")
    assert str(chat.url) == "http://127.0.0.1:11434/v1/chat/completions"
    assert json.loads(chat.content)["model"] == "qwen2.5-coder:7b"
    assert local_settings.llm_model == "llama3.2"

    # Switch back to llama3.2: it is cold, so it warms on its own (per-model warm state).
    set_llm_desk_choice(db, provider="local", model="llama3.2")
    db.commit()
    stub.calls.clear()
    again = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert again.status_code == 200
    assert again.headers[WARMUP_HEADER] == WARMUP_WARMED
    assert [json.loads(r.content)["model"] for r in stub.requests("generate")] == ["llama3.2"]
    assert json.loads(stub.requests("chat")[0].content)["model"] == "llama3.2"
