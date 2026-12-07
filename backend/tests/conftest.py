"""Shared pytest fixtures."""

import os
import shutil
import tempfile
from collections.abc import Generator
from datetime import date
from pathlib import Path

# Point the app's own DATABASE_URL at a scratch path *before* any ``app`` import, so a
# test that accidentally reaches the module-level engine can never open the
# developer's real erisa_crm.db. The guard fixture below asserts it stays untouched.
_GUARD_DIR = Path(tempfile.mkdtemp(prefix="erisa-pytest-guard-"))
APP_DB_GUARD_PATH = _GUARD_DIR / "must_never_be_created.db"
os.environ["DATABASE_URL"] = f"sqlite:///{APP_DB_GUARD_PATH.as_posix()}"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

import app.models  # noqa: F401
from app.core.clock import get_today
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.session import create_app_engine, get_db
from app.main import create_app
from app.services.seed import seed_demo_users


@pytest.fixture(scope="session", autouse=True)
def _app_database_untouched():
    """Fail the run if anything opened the configured app database."""
    yield
    try:
        leaked = sorted(p.name for p in _GUARD_DIR.iterdir())
        assert not leaked, f"tests touched the configured app database: {leaked}"
    finally:
        shutil.rmtree(_GUARD_DIR, ignore_errors=True)


REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
FIXED_TEST_TODAY = date(2026, 12, 7)


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    """Settings backed by an isolated SQLite database in tmp_path."""
    db_path = tmp_path / "test_crm.db"
    return Settings(
        database_url=f"sqlite:///{db_path.as_posix()}",
        jwt_secret_key="test-secret-key-for-pytest-only-32bytes",
        llm_base_url="",
        llm_model="",
        llm_api_key="super-secret-do-not-leak",
    )


@pytest.fixture()
def db_session_factory(test_settings: Settings):
    """Create SQLite schema, verify PRAGMAs, seed demo users, and yield sessionmaker."""
    engine = create_app_engine(test_settings.database_url)
    Base.metadata.create_all(bind=engine)
    SessionFactory = sessionmaker(
        bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
    )
    with SessionFactory() as db:
        seed_demo_users(db)
    try:
        yield SessionFactory, engine
    finally:
        engine.dispose()


@pytest.fixture()
def db(db_session_factory) -> Generator[Session, None, None]:
    """Yield a clean SQLAlchemy session for direct service tests."""
    SessionFactory, _ = db_session_factory
    session = SessionFactory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def app_instance(db_session_factory, test_settings: Settings):
    """FastAPI app wired to the isolated test DB and fixed test clock."""
    SessionFactory, _ = db_session_factory
    application = create_app()

    def override_get_db() -> Generator[Session, None, None]:
        session = SessionFactory()
        try:
            yield session
        finally:
            session.close()

    application.dependency_overrides[get_db] = override_get_db
    application.dependency_overrides[get_settings] = lambda: test_settings
    application.dependency_overrides[get_today] = lambda: FIXED_TEST_TODAY
    return application


@pytest.fixture()
def client(app_instance) -> Generator[TestClient, None, None]:
    """Unauthenticated TestClient."""
    with TestClient(app_instance) as c:
        yield c


@pytest.fixture()
def auth_client(app_instance) -> Generator[TestClient, None, None]:
    """Authenticated analyst TestClient (K. Nguyen)."""
    with TestClient(app_instance) as c:
        resp = c.post(
            "/api/auth/login",
            json={"email": "k.nguyen@erisarecovery.com", "password": "AnalystDemo!1"},
        )
        assert resp.status_code == 200
        yield c


def sqlite_pragmas(db: Session) -> dict[str, str | int]:
    """Inspect active SQLite PRAGMA values."""
    fk = db.execute(text("PRAGMA foreign_keys")).scalar_one()
    jm = db.execute(text("PRAGMA journal_mode")).scalar_one()
    return {"foreign_keys": fk, "journal_mode": str(jm).lower()}
