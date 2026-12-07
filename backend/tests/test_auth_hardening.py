"""Self-registration is gone; login is throttled and constant-work for unknown emails."""

import pytest
from sqlalchemy import func, select

from app.models.user import User
from app.services.login_throttle import LoginThrottle

KNOWN = "k.nguyen@erisarecovery.com"
GOOD = "AnalystDemo!1"


def _login(client, email=KNOWN, password=GOOD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


# -- no public registration ------------------------------------------------------


def test_anonymous_register_is_not_available(client, db):
    before = db.scalar(select(func.count()).select_from(User))
    for method in ("post", "put", "get"):
        resp = getattr(client, method)(
            "/api/auth/register",
            **(
                {}
                if method == "get"
                else {
                    "json": {
                        "email": "intruder@example.com",
                        "password": "Intruder!123",
                        "full_name": "Intruder",
                    }
                }
            ),
        )
        assert resp.status_code in (404, 405, 403), (method, resp.status_code)
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(User)) == before
    assert db.scalar(select(User).where(User.email == "intruder@example.com")) is None
    assert client.get("/api/auth/me").status_code == 401
    assert "/api/auth/register" not in client.get("/openapi.json").json()["paths"]


def test_existing_login_still_works(client):
    resp = _login(client)
    assert resp.status_code == 200
    assert resp.json()["user"]["email"] == KNOWN
    assert client.get("/api/auth/me").status_code == 200


# -- throttle unit ---------------------------------------------------------------


def test_throttle_blocks_after_max_failures_and_expires():
    now = [1000.0]
    t = LoginThrottle(max_failures=3, window_seconds=60, clock=lambda: now[0])
    for _ in range(3):
        assert t.retry_after("a@x.com", "1.1.1.1") is None
        t.record_failure("a@x.com", "1.1.1.1")
    assert t.retry_after("a@x.com", "1.1.1.1") == 61
    # Other email / other address are independent buckets.
    assert t.retry_after("b@x.com", "1.1.1.1") is None
    assert t.retry_after("a@x.com", "2.2.2.2") is None
    now[0] += 59
    assert t.retry_after("a@x.com", "1.1.1.1") is not None
    now[0] += 2
    assert t.retry_after("a@x.com", "1.1.1.1") is None


def test_throttle_reset_and_memory_cap(monkeypatch):
    t = LoginThrottle(max_failures=1, window_seconds=60, clock=lambda: 0.0)
    t.record_failure("a@x.com", "ip")
    assert t.retry_after("a@x.com", "ip") is not None
    t.reset("a@x.com", "ip")
    assert t.retry_after("a@x.com", "ip") is None

    monkeypatch.setattr("app.services.login_throttle.MAX_TRACKED_KEYS", 5)
    for i in range(20):
        t.record_failure(f"u{i}@x.com", "ip")
    assert len(t._failures) <= 5


def test_throttle_cap_never_evicts_a_locked_key(monkeypatch):
    monkeypatch.setattr("app.services.login_throttle.MAX_TRACKED_KEYS", 5)
    t = LoginThrottle(max_failures=3, window_seconds=60, clock=lambda: 0.0)
    for _ in range(3):
        t.record_failure("victim@x.com", "ip")
    assert t.retry_after("victim@x.com", "ip") is not None

    # Thousands of single failures on other emails must not push the victim out.
    for i in range(2000):
        t.record_failure(f"spray{i}@x.com", "ip")
    assert len(t._failures) <= 5
    assert t.retry_after("victim@x.com", "ip") is not None


def test_throttle_cap_evicts_expired_before_unlocked(monkeypatch):
    monkeypatch.setattr("app.services.login_throttle.MAX_TRACKED_KEYS", 3)
    now = [0.0]
    t = LoginThrottle(max_failures=2, window_seconds=60, clock=lambda: now[0])
    t.record_failure("old@x.com", "ip")
    now[0] = 30.0
    t.record_failure("fresh1@x.com", "ip")
    t.record_failure("fresh2@x.com", "ip")
    now[0] = 61.0  # "old" has expired; the two fresh keys have not.
    t.record_failure("new@x.com", "ip")
    assert ("old@x.com", "ip") not in t._failures
    assert ("fresh1@x.com", "ip") in t._failures
    assert ("fresh2@x.com", "ip") in t._failures
    assert ("new@x.com", "ip") in t._failures


def test_throttle_full_of_locked_keys_does_not_track_new_key(monkeypatch):
    monkeypatch.setattr("app.services.login_throttle.MAX_TRACKED_KEYS", 2)
    t = LoginThrottle(max_failures=1, window_seconds=60, clock=lambda: 0.0)
    t.record_failure("a@x.com", "ip")
    t.record_failure("b@x.com", "ip")
    t.record_failure("c@x.com", "ip")
    assert set(t._failures) == {("a@x.com", "ip"), ("b@x.com", "ip")}
    assert t.retry_after("a@x.com", "ip") is not None
    assert t.retry_after("b@x.com", "ip") is not None
    assert t.retry_after("c@x.com", "ip") is None


# -- throttle through the API ----------------------------------------------------


def test_sixth_failed_login_is_429_even_with_correct_password(client):
    for _ in range(5):
        assert _login(client, password="Wrong!Pass1").status_code == 401
    blocked = _login(client, password="Wrong!Pass1")
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0
    # Correct password is refused too while locked out, and sets no session.
    assert _login(client).status_code == 429
    assert client.get("/api/auth/me").status_code == 401


def test_lockout_is_per_email(client):
    for _ in range(5):
        _login(client, password="Wrong!Pass1")
    assert _login(client, password="Wrong!Pass1").status_code == 429
    assert _login(client, email="m.chen@erisarecovery.com").status_code == 200


def test_unknown_email_counts_toward_lockout(client):
    for _ in range(5):
        assert _login(client, email="nobody@example.com", password="x").status_code == 401
    assert _login(client, email="nobody@example.com", password="x").status_code == 429
    # Case/whitespace variants of the same email share the bucket.
    assert _login(client, email="  NOBODY@example.com ", password="x").status_code == 429


def test_success_resets_failure_count(client):
    for _ in range(4):
        assert _login(client, password="Wrong!Pass1").status_code == 401
    assert _login(client).status_code == 200
    for _ in range(4):
        assert _login(client, password="Wrong!Pass1").status_code == 401
    assert _login(client).status_code == 200


def test_lockout_lifts_after_window(client):
    now = [0.0]
    client.app.state.login_throttle = LoginThrottle(
        max_failures=5, window_seconds=900, clock=lambda: now[0]
    )
    for _ in range(5):
        _login(client, password="Wrong!Pass1")
    assert _login(client).status_code == 429
    now[0] += 901
    assert _login(client).status_code == 200


# -- timing: always one password verification -------------------------------------


@pytest.mark.parametrize(
    "email", ["nobody@example.com", KNOWN]
)
def test_login_verifies_a_hash_for_known_and_unknown_emails(client, monkeypatch, email):
    from app.api import auth as auth_module

    seen: list[str] = []
    real = auth_module.verify_password

    def spy(plain, hashed):
        seen.append(hashed)
        return real(plain, hashed)

    monkeypatch.setattr(auth_module, "verify_password", spy)
    assert _login(client, email=email, password="Wrong!Pass1").status_code == 401
    assert len(seen) == 1
    assert seen[0].startswith("$argon2")
