"""Tests for /api/local/runtime, /api/local/warmup, caching, and secret safety."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from app.services import local_runtime
from app.services.llm_target import set_llm_desk_choice
from app.services.local_runtime import clear_runtime_cache, derive_ollama_origin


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


_REAL_HTTPX_CLIENT = httpx.Client


def _patch_httpx_transport(monkeypatch: pytest.MonkeyPatch, handler) -> None:
    transport = httpx.MockTransport(handler)

    def _client_factory(*args, **kwargs):
        kwargs["transport"] = transport
        return _REAL_HTTPX_CLIENT(*args, **kwargs)

    monkeypatch.setattr(local_runtime.httpx, "Client", _client_factory)


def test_derive_ollama_origin():
    assert derive_ollama_origin("http://127.0.0.1:11434/v1") == "http://127.0.0.1:11434"
    assert derive_ollama_origin("http://127.0.0.1:11434/v1/") == "http://127.0.0.1:11434"
    assert derive_ollama_origin("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"


def test_health_reports_local_configuration_without_secrets(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert set(data) == {"status", "db_ok", "llm_configured", "schema_current"}
    assert "llm_api_key" not in data
    assert "super-secret-do-not-leak" not in resp.text


def test_local_runtime_requires_auth(client):
    resp = client.get("/api/local/runtime")
    assert resp.status_code == 401


def test_local_runtime_unconfigured_defaults(auth_client):
    resp = auth_client.get("/api/local/runtime")
    assert resp.status_code == 200
    body = resp.json()

    assert body["llm_configured"] is False
    assert body["llm_reachable"] is False
    assert body["llm_model"] == ""
    assert body["llm_timeout_seconds"] == 120
    assert body["warmup_recommended"] is False
    assert body["cache"] == {"ollama_tags_cached": False, "ttl_seconds": 15}
    assert body["hardware"]["profile"] == "local-workstation"
    assert "asus" not in body["hardware"]["profile"]
    assert "4070" not in str(body["hardware"]).lower()
    assert "recommended_model" not in body["hardware"]
    assert "super-secret-do-not-leak" not in resp.text
    assert "llm_api_key" not in resp.text


def test_local_runtime_mocked_tags_200_and_cache(auth_client, test_settings, monkeypatch):
    test_settings.llm_base_url = "http://127.0.0.1:11434/v1"
    test_settings.llm_model = "llama3.2"
    test_settings.llm_timeout_seconds = 120.0

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "llama3.2:latest"}]})
        return httpx.Response(
            200,
            json={"models": [{"name": "llama3.2:latest"}, {"name": "qwen2.5-coder:7b"}]},
        )

    _patch_httpx_transport(monkeypatch, handler)

    first = auth_client.get("/api/local/runtime")
    assert first.status_code == 200
    body1 = first.json()
    assert body1["llm_configured"] is True
    assert body1["llm_reachable"] is True
    assert body1["llm_model"] == "llama3.2"
    assert body1["llm_timeout_seconds"] == 120
    assert body1["ollama_detected"] is True
    assert body1["warmup_recommended"] is True
    assert body1["cache"] == {"ollama_tags_cached": False, "ttl_seconds": 15}
    assert body1["hardware"]["profile"] == "local-workstation"
    assert "recommended_model" not in body1["hardware"]
    assert "super-secret-do-not-leak" not in first.text
    assert "llm_api_key" not in first.text

    assert [r.url.path for r in calls] == ["/v1/models", "/api/tags"]
    assert "authorization" not in calls[1].headers

    # Second call within 15s should use the in-memory /api/tags cache
    second = auth_client.get("/api/local/runtime")
    assert second.status_code == 200
    body2 = second.json()
    assert body2["llm_reachable"] is True
    assert body2["cache"] == {"ollama_tags_cached": True, "ttl_seconds": 15}
    assert len(calls) == 2


def test_ollama_detection_is_cached_per_origin_and_details_expire(test_settings):
    test_settings.llm_base_url = "http://generic.example/compatible/v1"
    test_settings.llm_model = "chosen"
    tags_hosts = []

    def handler(request):
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "chosen"}]})
        assert request.url.path == "/api/tags"
        tags_hosts.append(request.url.host)
        if request.url.host == "generic.example":
            return httpx.Response(404)
        return httpx.Response(200, json={"models": []})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        assert not local_runtime.get_local_runtime(test_settings, http_client=client, now=0)["ollama_detected"]
        assert not local_runtime.get_local_runtime(test_settings, http_client=client, now=30)["ollama_detected"]

        test_settings.llm_base_url = "http://ollama.example/v1"
        assert local_runtime.get_local_runtime(test_settings, http_client=client, now=31)["ollama_detected"]
        assert local_runtime.get_local_runtime(test_settings, http_client=client, now=60)["ollama_detected"]
        assert tags_hosts == ["generic.example", "ollama.example"]

        details = local_runtime.probe_ollama_tags(
            "http://ollama.example", refresh_details=True, http_client=client, now=61
        )
        assert details.detected and details.models == () and not details.cached
        assert tags_hosts == ["generic.example", "ollama.example", "ollama.example"]


def test_local_runtime_mocked_connection_error(auth_client, test_settings, monkeypatch, caplog):
    test_settings.llm_base_url = "http://127.0.0.1:11434/v1"
    test_settings.llm_model = "llama3.2"

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_httpx_transport(monkeypatch, handler)

    with caplog.at_level(logging.WARNING):
        resp = auth_client.get("/api/local/runtime")

    assert resp.status_code == 200
    body = resp.json()
    assert body["llm_configured"] is True
    assert body["llm_reachable"] is None
    assert body["warmup_recommended"] is False
    assert body["cache"] == {"ollama_tags_cached": False, "ttl_seconds": 15}
    assert "super-secret-do-not-leak" not in resp.text
    assert "super-secret-do-not-leak" not in caplog.text


def test_local_warmup_auth_unconfigured_and_mocked_responses(
    client, auth_client, test_settings, monkeypatch
):
    # Unauthenticated -> 401
    assert client.post("/api/local/warmup").status_code == 401

    # Unconfigured -> 503 exact detail
    r_unconf = auth_client.post("/api/local/warmup")
    assert r_unconf.status_code == 503
    assert r_unconf.json() == {"detail": "Local LLM is not configured."}

    # Configured -> mocked generate 200
    test_settings.llm_base_url = "http://127.0.0.1:11434/v1"
    test_settings.llm_model = "llama3.2"
    test_settings.llm_timeout_seconds = 120.0

    captured: list[tuple[str, dict, dict[str, str]]] = []

    def ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:latest"}]})
        payload = json.loads(request.content.decode("utf-8"))
        captured.append((str(request.url), payload, dict(request.headers)))
        return httpx.Response(
            200,
            json={
                "model": "llama3.2",
                "response": "ECHO_JUNK_DO_NOT_RETURN",
                "done": True,
                "load_duration": 2_000_000_000,
                "total_duration": 3_500_000_000,
                "eval_count": 2,
            },
        )

    _patch_httpx_transport(monkeypatch, ok_handler)

    r_ok = auth_client.post("/api/local/warmup")
    assert r_ok.status_code == 200
    assert r_ok.json() == {
        "ok": True,
        "llm_model": "llama3.2",
        "warm": True,
        "load_duration_ms": 2000,
        "total_duration_ms": 3500,
        "eval_count": 2,
    }
    assert "ECHO_JUNK_DO_NOT_RETURN" not in r_ok.text
    assert "super-secret-do-not-leak" not in r_ok.text

    assert len(captured) == 1
    url, payload, headers = captured[0]
    assert url == "http://127.0.0.1:11434/api/generate"
    assert payload == {"model": "llama3.2", "prompt": "ok", "stream": False}
    assert "authorization" not in {k.lower() for k in headers}

    # Once warmed, runtime marks warmup_recommended=False
    r_runtime = auth_client.get("/api/local/runtime")
    assert r_runtime.status_code == 200
    assert r_runtime.json()["warmup_recommended"] is False

    # Network / timeout -> 200 ok=False warm=False error="unreachable" (never 500)
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    _patch_httpx_transport(monkeypatch, timeout_handler)

    r_timeout = auth_client.post("/api/local/warmup")
    assert r_timeout.status_code == 200
    assert r_timeout.json() == {
        "ok": False,
        "llm_model": "llama3.2",
        "warm": False,
        "error": "unreachable",
    }
    assert "super-secret-do-not-leak" not in r_timeout.text
