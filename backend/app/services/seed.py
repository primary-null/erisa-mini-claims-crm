"""Seed demo users required by API_CONTRACT.md."""

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.user import User
from app.services.desk_policy import ensure_desk_policy
from app.services.llm_target import ensure_llm_desk_choice

DEMO_USERS: list[tuple[str, str, str, str]] = [
    ("k.nguyen@erisarecovery.com", "K. Nguyen", "analyst", "AnalystDemo!1"),
    ("m.chen@erisarecovery.com", "M. Chen", "analyst", "AnalystDemo!1"),
    ("admin@erisarecovery.com", "System Admin", "admin", "AdminDemo!1"),
]


def seed_demo_users(db: Session) -> int:
    """Insert missing demo users idempotently. Returns count of newly created users."""
    created = 0
    for email, full_name, role, raw_password in DEMO_USERS:
        # Select only the id so startup does not depend on newer optional
        # users columns (e.g. desk_layout) before `alembic upgrade head`.
        existing = db.scalar(select(User.id).where(User.email == email))
        if existing is None:
            db.add(
                User(
                    email=email,
                    full_name=full_name,
                    role=role,
                    password_hash=hash_password(raw_password),
                    is_active=True,
                )
            )
            created += 1
    bind = db.get_bind()
    inspector = inspect(bind) if bind is not None else None
    if inspector is not None and inspector.has_table("desk_policy"):
        ensure_desk_policy(db)
    if inspector is not None and inspector.has_table("llm_desk_choice"):
        # Follows LLM_MODEL until an admin pins a model in Settings.
        ensure_llm_desk_choice(db, get_settings())
    db.commit()
    return created
