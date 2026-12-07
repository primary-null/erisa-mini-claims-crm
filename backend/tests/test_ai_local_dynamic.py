"""Chat Completions integration for both AI routes and optional Ollama warmup."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import httpx
import pytest
from sqlalchemy import select

from app.core.phi import contains_phi
from app.models.audit import AuditLog
from app.models.claim import Claim
from app.models.llm import LlmDeskChoice
from app.services import ai_service, local_runtime
from app.services.dashboard import compute_recovery_dashboard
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
        elif path == "/v1/models":
            kind, mode = "models", "ok"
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
        if kind == "models":
            return httpx.Response(200, json={"data": [{"id": "llama3.2:latest"}]})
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


def test_detected_ollama_supports_explicit_warmup_and_direct_generation(
    auth_client, db, local_settings, h04_claim_id, monkeypatch
):
    stub = OllamaStub()
    _patch_httpx(monkeypatch, stub)

    runtime = auth_client.get("/api/local/runtime").json()
    assert runtime["ollama_detected"] is True
    assert runtime["warmup_recommended"] is True
    assert stub.kinds() == ["models", "tags"]

    claim = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert claim.status_code == 200, claim.text
    assert claim.json()["verified_status"] == "In Review"
    assert claim.json()["verified_paid_amount_cents"] == 0
    dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert dash.status_code == 200, dash.text
    assert dash.json()["read_only"] is True
    assert WARMUP_HEADER not in claim.headers and WARMUP_HEADER not in dash.headers
    assert stub.kinds() == ["models", "tags", "chat", "chat"]

    warmup = auth_client.post("/api/local/warmup")
    assert warmup.json() == {"ok": True, "llm_model": "llama3.2", "warm": True}
    assert auth_client.get("/api/local/runtime").json()["warmup_recommended"] is False
    assert stub.kinds() == ["models", "tags", "chat", "chat", "generate"]
    _assert_non_phi_side_channel(stub)
    for log in db.scalars(select(AuditLog)).all():
        assert not contains_phi(json.dumps(log.details or {}))


def test_chat_timeout_returns_503_without_probes(auth_client, local_settings, monkeypatch):
    stub = OllamaStub(chat="timeout")
    _patch_httpx(monkeypatch, stub)

    resp = auth_client.post("/api/dashboard/ai-narrative")
    assert resp.status_code == 503
    assert resp.json()["detail"] == "LLM provider is unreachable or timed out."
    assert stub.kinds() == ["chat"]


@pytest.mark.parametrize(
    ("completion", "claim_bullets", "claim_steps", "dashboard_highlights"),
    [
        ({"bullets": None, "next_steps": 7, "highlights": None}, [], [], []),
        (
            {"bullets": "no list", "next_steps": [None, " Follow up "], "highlights": [{}, "Review"]},
            [], ["Follow up"], ["Review"],
        ),
        ({"summary": 42, "narrative": None}, None, None, None),
        ({}, None, None, None),
        (None, None, None, None),
    ],
)
def test_chat_handles_unexpected_completion_shapes(
    auth_client, local_settings, h04_claim_id, monkeypatch,
    completion, claim_bullets, claim_steps, dashboard_highlights,
):
    def handler(request):
        assert request.url.path == "/v1/chat/completions"
        assert set(json.loads(request.content)) == {"model", "messages"}
        if completion is None:
            return httpx.Response(200, text="not a JSON envelope")
        if isinstance(completion, str):
            return httpx.Response(200, json={"choices": [{"message": {"content": completion}}]})
        if claim_bullets is None:
            return _chat_ok(completion)
        return _chat_ok({"summary": "Review is pending.", "narrative": "Recovery is steady.", **completion})

    _patch_httpx(monkeypatch, handler)
    claim = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    dashboard = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert claim.status_code == dashboard.status_code == 200
    if claim_bullets is None:
        assert claim.json()["summary"].startswith("Workflow status is In Review")
        assert dashboard.json()["narrative"].startswith("Matched recoveries total")
    else:
        assert claim.json()["summary"] == "Review is pending."
        assert claim.json()["bullets"] == claim_bullets
        assert claim.json()["next_steps"] == claim_steps
        assert dashboard.json()["narrative"] == "Recovery is steady."
        assert dashboard.json()["highlights"] == dashboard_highlights


@pytest.mark.parametrize("invented_amount", [False, True])
def test_chat_uses_local_display_aliases(
    auth_client, db, local_settings, h04_claim_id, monkeypatch, invented_amount
):
    claim = db.get(Claim, h04_claim_id)
    hospital_name = "Mercy PT-99999"
    payer_name = "Example Health MBR-123456 $8.88"
    claim.account.hospital_name = hospital_name
    claim.payer.name = payer_name
    db.commit()

    dashboard = compute_recovery_dashboard(db, month="2026-11", calendar_month="2026-11")
    hospital_index = next(i for i, row in enumerate(dashboard.by_hospital) if row.hospital_name == hospital_name)
    payer_index = next(i for i, row in enumerate(dashboard.by_payer) if row.payer_name == payer_name)
    suffix = " for $987,654,321.99" if invented_amount else ""

    def handler(request):
        raw = request.content.decode("utf-8")
        assert hospital_name not in raw and payer_name not in raw
        assert "PT-99999" not in raw and "MBR-123456" not in raw
        messages = json.loads(raw)["messages"]
        facts = json.loads(messages[1]["content"].split(">\n", 1)[1].split("\n</", 1)[0])
        if "operations analyst" in messages[0]["content"]:
            hospital = facts["by_hospital"][hospital_index]["hospital_name"]
            payer = facts["by_payer"][payer_index]["payer_name"]
            assert hospital == f"Hospital {hospital_index + 1}"
            assert payer == f"Payer {payer_index + 1}"
            return _chat_ok({"narrative": f"{hospital} worked with {payer}{suffix}.", "highlights": [payer]})
        assert facts["hospital_name"] == "Hospital 1"
        assert facts["payer_name"] == "Payer 1"
        return _chat_ok({
            "summary": f"Hospital 1 worked with Payer 1{suffix}.",
            "bullets": ["Hospital 1"],
            "next_steps": ["Follow up with Payer 1."],
        })

    _patch_httpx(monkeypatch, handler)
    summary = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    narrative = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert summary.status_code == narrative.status_code == 200
    if invented_amount:
        assert summary.json()["summary"].startswith("Workflow status is In Review")
        assert narrative.json()["narrative"].startswith("Matched recoveries total")
    else:
        # These names carry identifier-like text and a dollar amount, so they would fail
        # the PHI and dollar checks: the reply keeps the placeholders.
        assert summary.json()["summary"] == "Hospital 1 worked with Payer 1."
        assert summary.json()["bullets"] == ["Hospital 1"]
        assert summary.json()["next_steps"] == ["Follow up with Payer 1."]
        assert narrative.json()["narrative"] == (
            f"Hospital {hospital_index + 1} worked with Payer {payer_index + 1}."
        )
        combined = json.dumps([summary.json(), narrative.json()])
        assert "PT-99999" not in combined and "MBR-123456" not in combined
        assert "$8.88" not in combined


def test_clean_display_names_are_restored_in_the_reply(
    auth_client, db, local_settings, h04_claim_id, monkeypatch
):
    claim = db.get(Claim, h04_claim_id)
    claim.account.hospital_name = "Mercy General"
    claim.payer.name = "Example Health"
    db.commit()

    def handler(request):
        raw = request.content.decode("utf-8")
        assert "Mercy General" not in raw and "Example Health" not in raw
        return _chat_ok({
            "summary": "Hospital 1 worked with Payer 1.",
            "bullets": [],
            "next_steps": ["Follow up with Payer 1."],
        })

    _patch_httpx(monkeypatch, handler)
    summary = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert summary.status_code == 200
    assert summary.json()["summary"] == "Mercy General worked with Example Health."
    assert summary.json()["next_steps"] == ["Follow up with Example Health."]


@pytest.mark.parametrize("status", [400, 404])
def test_missing_model_has_actionable_502(
    auth_client, db, local_settings, h04_claim_id, monkeypatch, status
):
    set_llm_desk_choice(db, provider="local", model="llama3.1")
    db.commit()
    def handler(request):
        assert request.url.path == "/v1/chat/completions"
        error = {"code": "model_not_found"} if status == 400 else {}
        return httpx.Response(status, json={"error": {**error, "message": SECRET}})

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
    requests = []
    monkeypatch.setattr(local_runtime, "TAGS_CACHE_TTL_SECONDS", 0)

    def handler(request):
        requests.append(request.url.path)
        if request.url.path == "/api/tags":
            assert "authorization" not in request.headers
            assert request.extensions["timeout"]["read"] == 2.0
            if tags == "timeout":
                raise httpx.ReadTimeout("timed out", request=request)
            return httpx.Response(tags)
        assert request.headers["authorization"] == f"Bearer {SECRET}"
        if request.url.path == "/v1/models":
            assert request.method == "GET"
            assert not request.content
            return httpx.Response(models_status, json={"data": [{"id": model}]})
        assert request.url.path == "/v1/chat/completions"
        assert request.extensions["timeout"]["read"] == 120.0
        assert json.loads(request.content)["model"] == model
        return _chat_ok(CLAIM_JSON)

    _patch_httpx(monkeypatch, handler)
    for _ in range(3):
        runtime = auth_client.get("/api/local/runtime").json()
        assert runtime["llm_reachable"] is (True if models_status == 200 else None)
        assert runtime["ollama_detected"] is False
        assert runtime["warmup_recommended"] is False
        resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
        assert resp.status_code == 200, resp.text
        assert WARMUP_HEADER not in resp.headers
    assert requests == [
        "/v1/models", "/api/tags", "/v1/chat/completions",
        "/v1/models", "/v1/chat/completions",
        "/v1/models", "/v1/chat/completions",
    ]
    assert auth_client.post("/api/local/warmup").json() == {
        "ok": True, "llm_model": model, "warm": False,
    }
    assert len(requests) == 7


def test_hanging_tags_times_out_without_blocking_chat(local_settings, monkeypatch):
    # Prove ordering, not wall-clock speed: the tags probe is held open until chat
    # has returned, with a probe timeout long enough that it cannot expire first.
    monkeypatch.setattr(local_runtime, "TAGS_PROBE_TIMEOUT_SECONDS", 30)
    tags_started = Event()
    release_tags = Event()
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def send_json(self, payload):
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            calls.append(self.path)
            if self.path == "/api/tags":
                tags_started.set()
                release_tags.wait(10)
            elif self.path == "/v1/models":
                self.send_json({"data": [{"id": "llama3.2"}]})
            else:
                self.send_error(404)

        def do_POST(self):
            calls.append(self.path)
            # Drain the body first: on Windows, replying with unread request bytes
            # can reset the socket and surface as a spurious connection error.
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/v1/chat/completions":
                self.send_json({"choices": [{"message": {"content": "generated"}}]})
            else:
                self.send_error(404)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        listener = Thread(target=server.serve_forever, daemon=True)
        listener.start()
        local_settings.llm_base_url = f"http://127.0.0.1:{server.server_port}/v1"
        try:
            with ThreadPoolExecutor() as pool:
                status = pool.submit(local_runtime.get_local_runtime, local_settings)
                assert tags_started.wait(5)
                assert ai_service.call_chat_completions([], settings=local_settings) == "generated"
                assert not status.done(), "chat should finish while /api/tags is outstanding"
                release_tags.set()
                runtime = status.result(timeout=10)
                assert runtime["llm_reachable"] is True
                assert runtime["ollama_detected"] is False
                assert local_runtime.get_local_runtime(local_settings)["ollama_detected"] is False
                assert calls == ["/v1/models", "/api/tags", "/v1/chat/completions"]
        finally:
            release_tags.set()
            server.shutdown()
            listener.join()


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


def test_inconclusive_ollama_probe_is_retried_but_a_definite_answer_is_kept():
    origin = "http://127.0.0.1:65530"
    replies = []

    def handler(request):
        kind = replies.pop(0)
        if kind == "timeout":
            raise httpx.ReadTimeout("timed out", request=request)
        if kind == "ollama":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest", "details": {}}]})
        return httpx.Response(kind)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    local_runtime.clear_runtime_cache()
    try:
        # Ollama still starting: inconclusive, so only a short negative.
        replies.append("timeout")
        assert local_runtime.probe_ollama_tags(origin, http_client=client, now=0).detected is False
        assert local_runtime.probe_ollama_tags(origin, http_client=client, now=30).detected is False
        replies.append("ollama")
        retry = local_runtime.TAGS_INCONCLUSIVE_RETRY_SECONDS + 1
        assert local_runtime.probe_ollama_tags(origin, http_client=client, now=retry).detected is True
        assert replies == []

        # A definite non-Ollama answer (404) is remembered: never probed again.
        local_runtime.clear_runtime_cache()
        replies.append(404)
        assert local_runtime.probe_ollama_tags(origin, http_client=client, now=0).detected is False
        assert local_runtime.probe_ollama_tags(origin, http_client=client, now=10_000).detected is False
        assert replies == []
    finally:
        client.close()
        local_runtime.clear_runtime_cache()


def test_plain_prose_reply_is_used_with_display_names_restored(
    auth_client, db, local_settings, h04_claim_id, monkeypatch
):
    claim = db.get(Claim, h04_claim_id)
    hospital_name = claim.account.hospital_name

    def handler(request):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Hospital 1 is waiting on clinical review."}}]}
        )

    _patch_httpx(monkeypatch, handler)
    claim_resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    dash_resp = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert claim_resp.status_code == dash_resp.status_code == 200
    assert claim_resp.json()["summary"] == f"{hospital_name} is waiting on clinical review."
    assert claim_resp.json()["bullets"] == [] and claim_resp.json()["next_steps"] == []
    # Dashboard aliases are positional, so only check the prose came through.
    assert dash_resp.json()["narrative"].endswith("is waiting on clinical review.")


def test_prose_reply_with_an_invented_amount_still_falls_back(
    auth_client, local_settings, h04_claim_id, monkeypatch
):
    def handler(request):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Paid $9,999,999.00 last week."}}]}
        )

    _patch_httpx(monkeypatch, handler)
    claim_resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert claim_resp.status_code == 200
    assert claim_resp.json()["summary"].startswith("Workflow status is In Review")


def test_restored_name_cannot_form_a_dollar_amount_or_phi_with_its_context(
    auth_client, db, local_settings, h04_claim_id, monkeypatch
):
    claim = db.get(Claim, h04_claim_id)
    claim.account.hospital_name = "123.45"
    db.commit()

    def handler(request):
        return _chat_ok({"summary": "Paid $Hospital 1 so far.", "bullets": [], "next_steps": []})

    _patch_httpx(monkeypatch, handler)
    resp = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    assert resp.status_code == 200
    assert "$123.45" not in resp.json()["summary"]
    assert "Hospital 1" in resp.json()["summary"]


def test_fenced_empty_json_reply_gets_the_ledger_fallback(
    auth_client, local_settings, h04_claim_id, monkeypatch
):
    def handler(request):
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "```json\n{}\n```"}}]}
        )

    _patch_httpx(monkeypatch, handler)
    claim = auth_client.post(f"/api/claims/{h04_claim_id}/ai-summary")
    dash = auth_client.post("/api/dashboard/ai-narrative", json={"month": "2026-11"})
    assert claim.json()["summary"].startswith("Workflow status is In Review")
    assert dash.json()["narrative"].startswith("Matched recoveries total")
