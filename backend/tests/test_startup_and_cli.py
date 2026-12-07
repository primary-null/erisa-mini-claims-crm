"""Startup never touches the database; demo users come from the CLI only."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

import app.cli as cli
from app.core.config import Settings
from app.db.base import Base
from app.db.session import create_app_engine, get_db
from app.main import create_app
from app.models.user import User
from app.services.seed import DEMO_USERS
from tests.conftest import APP_DB_GUARD_PATH, DATA_DIR

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture()
def empty_db(tmp_path):
    """Schema created (like `alembic upgrade head`), but no users and no data."""
    engine = create_app_engine(f"sqlite:///{(tmp_path / 'empty.db').as_posix()}")
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


def _user_count(factory) -> int:
    with factory() as db:
        return db.scalar(select(func.count()).select_from(User))


# -- no startup seeding -----------------------------------------------------------


def test_app_startup_does_not_seed_users(empty_db):
    application = create_app()

    def _db():
        with empty_db() as session:
            yield session

    application.dependency_overrides[get_db] = _db
    with TestClient(application) as client:
        assert client.get("/health").status_code == 200
    assert _user_count(empty_db) == 0
    # ...so nobody can sign in until the CLI seeds accounts.
    with TestClient(application) as client:
        resp = client.post(
            "/api/auth/login",
            json={"email": "admin@erisarecovery.com", "password": "AdminDemo!1"},
        )
        assert resp.status_code == 401


# -- CLI --------------------------------------------------------------------------


def test_cli_seed_demo_users_is_idempotent(empty_db, monkeypatch, capsys):
    monkeypatch.setattr(cli, "SessionLocal", empty_db)
    assert cli.main(["seed-demo-users"]) == 0
    assert json.loads(capsys.readouterr().out) == {"users_created": len(DEMO_USERS)}
    assert _user_count(empty_db) == len(DEMO_USERS)

    assert cli.main(["seed-demo-users"]) == 0
    assert json.loads(capsys.readouterr().out) == {"users_created": 0}
    assert _user_count(empty_db) == len(DEMO_USERS)


def test_cli_seed_users_alias_still_works(empty_db, monkeypatch, capsys):
    monkeypatch.setattr(cli, "SessionLocal", empty_db)
    assert cli.main(["seed-users"]) == 0
    assert json.loads(capsys.readouterr().out)["users_created"] == len(DEMO_USERS)


def test_plain_import_dir_never_creates_demo_accounts(empty_db, monkeypatch, capsys):
    monkeypatch.setattr(cli, "SessionLocal", empty_db)
    assert cli.main(["import-dir", str(DATA_DIR)]) == 0
    capsys.readouterr()
    assert _user_count(empty_db) == 0


def test_import_dir_failure_does_not_create_demo_accounts(empty_db, monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(cli, "SessionLocal", empty_db)
    assert cli.main(["import-dir", str(tmp_path), "--with-demo-users"]) == 1
    capsys.readouterr()
    assert _user_count(empty_db) == 0


def test_readme_flow_import_dir_seeds_demo_users_from_empty_db(empty_db, monkeypatch, capsys):
    monkeypatch.setattr(cli, "SessionLocal", empty_db)
    assert _user_count(empty_db) == 0
    assert cli.main(["import-dir", str(DATA_DIR), "--with-demo-users"]) == 0
    capsys.readouterr()
    assert _user_count(empty_db) == len(DEMO_USERS)

    # The seeded accounts can actually sign in.
    application = create_app()

    def _db():
        with empty_db() as session:
            yield session

    application.dependency_overrides[get_db] = _db
    with TestClient(application) as client:
        for email, _name, _role, password in DEMO_USERS:
            ok = client.post("/api/auth/login", json={"email": email, "password": password})
            assert ok.status_code == 200, email


# -- the configured app DB is never touched by the test suite ----------------------


def test_suite_database_url_points_at_scratch_guard_path():
    from app.core.config import get_settings

    assert get_settings().database_url == f"sqlite:///{APP_DB_GUARD_PATH.as_posix()}"
    assert not APP_DB_GUARD_PATH.exists()
    assert not Path(str(APP_DB_GUARD_PATH) + "-wal").exists()


def test_importing_and_starting_app_never_creates_the_configured_db(tmp_path):
    """Fresh process, DATABASE_URL -> scratch path: import + lifespan must not create it."""
    scratch = tmp_path / "scratch_app.db"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{scratch.as_posix()}"}
    code = (
        "from fastapi.testclient import TestClient\n"
        "import app.main as main\n"
        "from app.db import session\n"
        "with TestClient(main.app):\n"
        "    pass\n"
        "print(session.get_engine.cache_info().currsize)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "0"  # no engine was even built
    assert not scratch.exists()
    assert [p.name for p in tmp_path.iterdir()] == []


def test_session_local_connects_lazily_to_configured_url(tmp_path, monkeypatch):
    import app.db.session as session

    session.get_engine.cache_clear()
    session.get_sessionmaker.cache_clear()
    scratch = tmp_path / "lazy.db"
    monkeypatch.setattr(
        session, "get_settings", lambda: Settings(database_url=f"sqlite:///{scratch.as_posix()}")
    )
    try:
        assert not scratch.exists()
        db = session.SessionLocal()
        db.close()
        assert not scratch.exists()  # a Session alone does not connect
        with session.get_engine().connect():
            pass
        assert scratch.exists()
    finally:
        session.get_engine().dispose()
        session.get_engine.cache_clear()
        session.get_sessionmaker.cache_clear()
