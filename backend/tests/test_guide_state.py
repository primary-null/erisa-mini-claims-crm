"""Per-user progress through the in-app tour and first-visit tips (users.guide)."""

from sqlalchemy import select

from app.models.audit import AuditLog
from app.models.user import User

FRESH = {"tour": "unseen", "seen": []}


def test_a_new_user_has_never_been_offered_the_tour(client):
    login = client.post(
        "/api/auth/login",
        json={"email": "k.nguyen@erisarecovery.com", "password": "AnalystDemo!1"},
    )
    assert login.json()["user"]["guide"] == FRESH
    assert client.get("/api/auth/me").json()["user"]["guide"] == FRESH


def test_guide_progress_is_saved_and_deduplicated(auth_client):
    resp = auth_client.patch(
        "/api/auth/me",
        json={"guide": {"tour": "skipped", "seen": ["work-queue", "claim", "work-queue"]}},
    )
    assert resp.status_code == 200
    expected = {"tour": "skipped", "seen": ["work-queue", "claim"]}
    assert resp.json()["user"]["guide"] == expected
    assert auth_client.get("/api/auth/me").json()["user"]["guide"] == expected


def test_null_guide_resets_the_tour_and_tips(auth_client):
    auth_client.patch("/api/auth/me", json={"guide": {"tour": "done", "seen": ["dashboard"]}})
    reset = auth_client.patch("/api/auth/me", json={"guide": None})
    assert reset.status_code == 200
    assert reset.json()["user"]["guide"] == FRESH


def test_guide_update_leaves_the_desk_layout_alone(auth_client):
    layout = {"left": "import", "right": "dashboard"}
    auth_client.patch("/api/auth/me", json={"desk_layout": layout})
    body = auth_client.patch("/api/auth/me", json={"guide": {"tour": "later"}}).json()
    assert body["user"]["desk_layout"] == layout
    assert body["user"]["guide"] == {"tour": "later", "seen": []}


def test_guide_progress_is_not_written_to_the_audit_log(auth_client, db):
    auth_client.patch("/api/auth/me", json={"guide": {"tour": "done", "seen": ["import"]}})
    actions = set(db.scalars(select(AuditLog.action)))
    assert not any("guide" in action for action in actions)


def test_bad_guide_values_are_rejected(auth_client):
    for bad in (
        {"tour": "maybe"},
        {"seen": ["Work Queue"]},
        {"seen": ["x" * 40]},
        {"seen": [f"area-{n}" for n in range(33)]},
        {"tour": "done", "extra": True},
    ):
        resp = auth_client.patch("/api/auth/me", json={"guide": bad})
        assert resp.status_code == 422, bad


def test_malformed_stored_guide_reads_as_a_fresh_start(auth_client, db):
    user = db.scalar(select(User).where(User.email == "k.nguyen@erisarecovery.com"))
    user.guide = {"tour": "sideways", "seen": "not-a-list"}
    db.commit()
    assert auth_client.get("/api/auth/me").json()["user"]["guide"] == FRESH
