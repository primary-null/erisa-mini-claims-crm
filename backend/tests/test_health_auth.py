"""Tests for /health, SQLite PRAGMAs, Argon2 auth, and 401 guards."""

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
