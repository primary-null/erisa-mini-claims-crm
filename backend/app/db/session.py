"""Database engine and session management with SQLite WAL + FK PRAGMAs."""

from collections.abc import Generator
from functools import lru_cache

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


def configure_sqlite_pragmas(engine: Engine) -> None:
    """Attach SQLite PRAGMA setup on new DB-API connections."""

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def create_app_engine(database_url: str) -> Engine:
    """Build a SQLAlchemy engine for the given URL."""
    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(database_url, connect_args=connect_args, future=True)
    if is_sqlite:
        configure_sqlite_pragmas(engine)
    return engine


@lru_cache
def get_engine() -> Engine:
    """Build the app engine on first use, so importing the app never opens the database."""
    return create_app_engine(get_settings().database_url)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    """Session factory bound to :func:`get_engine` (created on first use)."""
    return sessionmaker(
        bind=get_engine(), autoflush=False, autocommit=False, expire_on_commit=False
    )


class _LazySessionLocal:
    """Callable stand-in for ``sessionmaker``: ``SessionLocal()`` returns a new Session."""

    def __call__(self, **kwargs) -> Session:
        return get_sessionmaker()(**kwargs)


SessionLocal = _LazySessionLocal()


def __getattr__(name: str):
    """Keep ``from app.db.session import engine`` working, lazily."""
    if name == "engine":
        return get_engine()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
