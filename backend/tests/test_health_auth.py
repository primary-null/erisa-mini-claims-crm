"""Tests for /health, SQLite PRAGMAs, Argon2 auth, and 401 guards."""

import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import create_app_engine, get_db
from tests.conftest import sqlite_pragmas


def test_health_and_no_secret_leak(client, db):
    pragmas = sqlite_pragmas(db)
    assert pragmas["foreign_keys"] == 1
    assert pragmas["journal_mode"] == "wal"

    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["db_ok"] is True
    assert data["llm_configured"] is False
    assert "super-secret-do-not-leak" not in resp.text
    assert "llm_api_key" not in data
    # JWT signing secret must never appear in the public health payload
    assert "test-secret-key-for-pytest-only-32bytes" not in resp.text
    assert set(data) == {"status", "db_ok", "llm_configured", "schema_current"}
    assert data["schema_current"] is False


def test_readiness_requires_migrations(app_instance, tmp_path):
    url = f"sqlite:///{(tmp_path / 'readiness.db').as_posix()}"
    engine = create_app_engine(url)

    def override_db():
        with Session(engine) as db:
            yield db

    app_instance.dependency_overrides[get_db] = override_db
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    try:
        with TestClient(app_instance) as client:
            live = client.get("/health")
            assert live.status_code == 200
            assert live.json()["db_ok"] is True
            assert live.json()["schema_current"] is False
            assert client.get("/health/ready").status_code == 503

            command.upgrade(config, "head")
            ready = client.get("/health/ready")
            assert ready.status_code == 200
            assert ready.json()["schema_current"] is True
            assert client.get("/health").json()["schema_current"] is True
    finally:
        engine.dispose()


def test_readiness_reports_unreachable_database(app_instance, tmp_path):
    engine = create_app_engine(f"sqlite:///{(tmp_path / 'missing' / 'db').as_posix()}")

    def override_db():
        with Session(engine) as db:
            yield db

    app_instance.dependency_overrides[get_db] = override_db
    try:
        with TestClient(app_instance) as client:
            live = client.get("/health")
            assert live.status_code == 200
            assert live.json()["db_ok"] is False
            ready = client.get("/health/ready")
            assert ready.status_code == 503
            assert ready.json()["schema_current"] is False
    finally:
        engine.dispose()


def test_auth_login_me_logout_and_401s(client):
    # Unauthenticated /api/auth/me returns 401
    assert client.get("/api/auth/me").status_code == 401

    # Invalid password fails with 401
    bad = client.post(
        "/api/auth/login",
        json={"email": "k.nguyen@erisarecovery.com", "password": "WrongPassword!"},
    )
    assert bad.status_code == 401

    # Valid login sets HttpOnly SameSite=Lax cookie
    ok = client.post(
        "/api/auth/login",
        json={"email": "k.nguyen@erisarecovery.com", "password": "AnalystDemo!1"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["user"]["email"] == "k.nguyen@erisarecovery.com"
    assert body["user"]["role"] == "analyst"
    assert "password_hash" not in body["user"]
    assert body["plan"]["key"] in {"desk", "recovery"}

    set_cookie = ok.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie
    assert "samesite=lax" in set_cookie.lower()

    # /me returns current user
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["full_name"] == "K. Nguyen"

    # Logout clears session
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/auth/me").status_code == 401


def test_health_sets_generated_request_id_header(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert set(resp.json()) == {"status", "db_ok", "llm_configured", "schema_current"}
    rid = resp.headers.get("X-Request-ID")
    assert rid
    assert rid not in resp.text


def test_cors_exposes_request_id(client):
    resp = client.get(
        "/health",
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert resp.status_code == 200
    exposed = {
        part.strip().lower()
        for part in (resp.headers.get("access-control-expose-headers") or "").split(",")
        if part.strip()
    }
    assert "x-request-id" in exposed
    assert "x-local-llm-warmup" not in exposed


def test_health_echoes_safe_request_id(client):
    resp = client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID") == "abc-123"
    assert set(resp.json()) == {"status", "db_ok", "llm_configured", "schema_current"}


def test_unsafe_request_id_is_replaced():
    from app.middleware.request_id import resolve_request_id

    for bad in ["", "has space", "a" * 129, "tab\there", "café"]:
        out = resolve_request_id(bad)
        assert out != bad
        assert len(out) == 36  # uuid4
    assert resolve_request_id("a" * 128) == "a" * 128
    assert len(resolve_request_id(None)) == 36


def test_request_id_bound_to_log_records(client, caplog):
    from fastapi import APIRouter

    from app.middleware.request_id import request_id_var

    log = logging.getLogger("tests.request_id")
    probe = APIRouter()

    @probe.get("/__rid_probe")
    def _probe() -> dict:
        log.info("inside request")
        return {}

    client.app.include_router(probe)
    with caplog.at_level(logging.INFO, logger="tests.request_id"):
        resp = client.get("/__rid_probe", headers={"X-Request-ID": "trace-xyz"})
        assert resp.headers["X-Request-ID"] == "trace-xyz"
        log.info("outside request")

    inside, outside = [record for record in caplog.records if record.name == log.name]
    assert inside.request_id == "trace-xyz"
    assert outside.request_id == "-"
    # Context is reset after the request completes.
    assert request_id_var.get() is None


def test_access_log_excludes_query_string(client, caplog):
    with caplog.at_level(logging.INFO, logger="app.access"):
        response = client.get("/health?q=private-search", headers={"X-Request-ID": "log-test"})

    assert response.status_code == 200
    access, = [record for record in caplog.records if record.name == "app.access"]
    assert access.request_id == "log-test"
    assert access.getMessage().startswith("GET /health status=200 duration_ms=")
    assert "private-search" not in caplog.text


def test_unhandled_error_returns_request_id_and_logs_safe_traceback(app_instance, caplog):
    def fail():
        private_input = "private-exception-input"
        raise RuntimeError(private_input)

    app_instance.add_api_route("/__error_probe", fail)
    origin = "http://127.0.0.1:5173"
    with TestClient(app_instance) as client:
        response = client.get("/__error_probe", headers={"Origin": origin})

    assert response.status_code == 500
    request_id = response.headers["X-Request-ID"]
    assert response.json() == {"detail": "Internal Server Error", "request_id": request_id}
    assert response.headers["access-control-allow-origin"] == origin
    error, = [record for record in caplog.records if record.name == "app.main"]
    assert error.request_id == request_id
    assert "Traceback" in error.getMessage()
    assert "RuntimeError" in error.getMessage()
    assert "private-exception-input" not in caplog.text


def test_blank_jwt_secret_generates_random_per_process_key(caplog):
    from app.core.config import DEFAULT_JWT_SECRET, Settings, check_jwt_secret

    settings = Settings(jwt_secret_key="", cookie_secure=False)
    assert settings.jwt_secret_key not in ("", DEFAULT_JWT_SECRET)
    assert len(settings.jwt_secret_key) >= 48  # token_urlsafe(48) is 64 chars

    check_jwt_secret(settings)
    assert "JWT_SECRET_KEY is not set" in caplog.text

    # One key per process: a second Settings() must sign/verify with the same key.
    assert Settings(jwt_secret_key="").jwt_secret_key == settings.jwt_secret_key


def test_placeholder_jwt_secret_is_replaced_even_when_cookies_are_secure(caplog):
    from app.core.config import DEFAULT_JWT_SECRET, Settings, check_jwt_secret

    settings = Settings(jwt_secret_key=DEFAULT_JWT_SECRET, cookie_secure=True)
    assert settings.jwt_secret_key != DEFAULT_JWT_SECRET  # nobody can forge cookies with it
    check_jwt_secret(settings)  # warns, does not refuse
    assert "per-process" in caplog.text

    # An explicitly configured key is used as-is and is silent.
    caplog.clear()
    real = Settings(jwt_secret_key="a-real-random-key-0123456789abcdef", cookie_secure=True)
    assert real.jwt_secret_key == "a-real-random-key-0123456789abcdef"
    check_jwt_secret(real)
    assert caplog.text == ""


def test_cookie_signed_with_generated_key_round_trips():
    from app.core.config import Settings
    from app.core.security import create_access_token, decode_access_token

    settings = Settings(jwt_secret_key="")
    token = create_access_token(user_id=7, role="analyst", settings=settings)
    assert decode_access_token(token, settings)["sub"] == "7"
    forged = create_access_token(
        user_id=7, role="admin", settings=Settings(jwt_secret_key="x" * 40)
    )
    assert decode_access_token(forged, settings) is None
