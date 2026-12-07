"""Admin back-office routes are role-gated."""


def test_admin_overview_requires_auth(client):
    assert client.get("/api/admin/overview").status_code == 401


def test_analyst_cannot_open_admin_overview(auth_client):
    response = auth_client.get("/api/admin/overview")
    assert response.status_code == 403
    assert response.json() == {"detail": "Admin access required"}


def test_admin_can_list_users(client):
    login = client.post(
        "/api/auth/login",
        json={"email": "admin@erisarecovery.com", "password": "AdminDemo!1"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "admin"

    overview = client.get("/api/admin/overview")
    assert overview.status_code == 200
    body = overview.json()
    assert body["analyst_count"] == 2
    assert body["lead_count"] == 0
    assert body["admin_count"] == 1
    assert body["plan"]["key"] == "desk"
    assert body["plan"]["can_upgrade"] is True
    emails = {row["email"] for row in body["users"]}
    assert emails == {
        "k.nguyen@erisarecovery.com",
        "m.chen@erisarecovery.com",
        "admin@erisarecovery.com",
    }
    assert all("password" not in row and "password_hash" not in row for row in body["users"])


def _login_admin(client):
    login = client.post(
        "/api/auth/login",
        json={"email": "admin@erisarecovery.com", "password": "AdminDemo!1"},
    )
    assert login.status_code == 200
    return login


def test_admin_promotes_analyst_to_lead_then_admin(client):
    _login_admin(client)
    overview = client.get("/api/admin/overview").json()
    nguyen = next(row for row in overview["users"] if row["email"] == "k.nguyen@erisarecovery.com")

    lead = client.patch(f"/api/admin/users/{nguyen['id']}", json={"role": "lead"})
    assert lead.status_code == 200
    assert lead.json()["role"] == "lead"

    admin = client.patch(f"/api/admin/users/{nguyen['id']}", json={"role": "admin"})
    assert admin.status_code == 200
    assert admin.json()["role"] == "admin"

    counts = client.get("/api/admin/overview").json()
    assert counts["lead_count"] == 0
    assert counts["admin_count"] == 2


def test_admin_cannot_demote_last_admin(client):
    _login_admin(client)
    overview = client.get("/api/admin/overview").json()
    admin_row = next(row for row in overview["users"] if row["email"] == "admin@erisarecovery.com")
    blocked = client.patch(f"/api/admin/users/{admin_row['id']}", json={"role": "analyst"})
    assert blocked.status_code == 422
    assert "last admin" in blocked.json()["detail"]


def test_admin_upgrades_desk_plan(client):
    _login_admin(client)
    first = client.post("/api/admin/plan/upgrade")
    assert first.status_code == 200
    assert first.json() == {"key": "recovery", "label": "Recovery", "can_upgrade": False}

    again = client.post("/api/admin/plan/upgrade")
    assert again.status_code == 200
    assert again.json()["key"] == "recovery"

    me = client.get("/api/auth/me")
    assert me.json()["plan"]["key"] == "recovery"


def test_analyst_cannot_promote_or_upgrade(auth_client):
    overview_users = auth_client.get("/api/admin/overview")
    assert overview_users.status_code == 403
    assert auth_client.patch("/api/admin/users/1", json={"role": "lead"}).status_code == 403
    assert auth_client.post("/api/admin/plan/upgrade").status_code == 403


# ---------------------------------------------------------------------------
# Default split-desk pairing (users.desk_layout)
# ---------------------------------------------------------------------------


def _user_id(client, email):
    overview = client.get("/api/admin/overview").json()
    return next(row["id"] for row in overview["users"] if row["email"] == email)


def test_me_and_login_include_null_desk_layout_by_default(client):
    login = client.post(
        "/api/auth/login",
        json={"email": "k.nguyen@erisarecovery.com", "password": "AnalystDemo!1"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["desk_layout"] is None
    assert client.get("/api/auth/me").json()["user"]["desk_layout"] is None


def test_analyst_can_patch_own_desk_layout(auth_client):
    layout = {"left": "import", "right": "work-queue"}
    resp = auth_client.patch("/api/auth/me", json={"desk_layout": layout})
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"user", "plan"}
    assert body["user"]["desk_layout"] == layout
    assert body["plan"]["key"] == "desk"
    assert auth_client.get("/api/auth/me").json()["user"]["desk_layout"] == layout

    cleared = auth_client.patch("/api/auth/me", json={"desk_layout": None})
    assert cleared.status_code == 200
    assert cleared.json()["user"]["desk_layout"] is None


def test_patch_me_desk_layout_is_audited_without_phi(auth_client, db):
    from sqlalchemy import select

    from app.models.audit import AuditLog

    layout = {"left": "dashboard", "right": "import"}
    assert auth_client.patch("/api/auth/me", json={"desk_layout": layout}).status_code == 200
    entry = db.scalars(
        select(AuditLog).where(AuditLog.action == "auth.update_desk_layout")
    ).one()
    assert entry.details == layout


def test_patch_me_requires_auth(client):
    resp = client.patch("/api/auth/me", json={"desk_layout": {"left": "import", "right": "dashboard"}})
    assert resp.status_code == 401


def test_patch_me_rejects_same_pane_and_unknown_surface(auth_client):
    same = auth_client.patch(
        "/api/auth/me", json={"desk_layout": {"left": "dashboard", "right": "dashboard"}}
    )
    assert same.status_code == 422
    unknown = auth_client.patch(
        "/api/auth/me", json={"desk_layout": {"left": "dashboard", "right": "claims"}}
    )
    assert unknown.status_code == 422
    missing = auth_client.patch("/api/auth/me", json={"desk_layout": {"left": "dashboard"}})
    assert missing.status_code == 422
    assert auth_client.get("/api/auth/me").json()["user"]["desk_layout"] is None


def test_analyst_cannot_set_another_users_desk_layout(auth_client):
    resp = auth_client.patch(
        "/api/admin/users/1",
        json={"desk_layout": {"left": "import", "right": "dashboard"}},
    )
    assert resp.status_code == 403


def test_admin_sets_desk_layout_for_a_user(client):
    _login_admin(client)
    chen_id = _user_id(client, "m.chen@erisarecovery.com")
    layout = {"left": "dashboard", "right": "work-queue"}

    resp = client.patch(f"/api/admin/users/{chen_id}", json={"desk_layout": layout})
    assert resp.status_code == 200
    body = resp.json()
    assert body["desk_layout"] == layout
    assert body["role"] == "analyst"
    assert body["is_active"] is True

    overview = client.get("/api/admin/overview").json()
    chen = next(row for row in overview["users"] if row["id"] == chen_id)
    assert chen["desk_layout"] == layout

    # Role-only PATCH leaves the pairing alone; explicit null clears it.
    promoted = client.patch(f"/api/admin/users/{chen_id}", json={"role": "lead"})
    assert promoted.json()["desk_layout"] == layout
    cleared = client.patch(f"/api/admin/users/{chen_id}", json={"desk_layout": None})
    assert cleared.status_code == 200
    assert cleared.json()["desk_layout"] is None
    assert cleared.json()["role"] == "lead"

    # The person sees the admin-set default on their own /me after sign-in.
    client.patch(f"/api/admin/users/{chen_id}", json={"desk_layout": layout})
    client.post("/api/auth/logout")
    login = client.post(
        "/api/auth/login",
        json={"email": "m.chen@erisarecovery.com", "password": "AnalystDemo!1"},
    )
    assert login.status_code == 200
    assert login.json()["user"]["desk_layout"] == layout


def test_admin_desk_layout_validation(client):
    _login_admin(client)
    chen_id = _user_id(client, "m.chen@erisarecovery.com")
    same = client.patch(
        f"/api/admin/users/{chen_id}", json={"desk_layout": {"left": "import", "right": "import"}}
    )
    assert same.status_code == 422
    unknown = client.patch(
        f"/api/admin/users/{chen_id}", json={"desk_layout": {"left": "reports", "right": "import"}}
    )
    assert unknown.status_code == 422
    chen = next(
        row for row in client.get("/api/admin/overview").json()["users"] if row["id"] == chen_id
    )
    assert chen["desk_layout"] is None


def test_alembic_adds_and_drops_users_desk_layout(tmp_path):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    backend_dir = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{(tmp_path / 'migrate.db').as_posix()}"
    cfg = Config()
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    def user_columns():
        engine = create_engine(url)
        try:
            return {col["name"] for col in inspect(engine).get_columns("users")}
        finally:
            engine.dispose()

    command.upgrade(cfg, "b5e1d7a3c9f2")
    assert "desk_layout" in user_columns()
    command.downgrade(cfg, "f2c6a8d1b7e4")
    cols = user_columns()
    assert "desk_layout" not in cols
    assert {"email", "role", "is_active"} <= cols
