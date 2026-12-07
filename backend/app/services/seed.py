"""Seed demo users required by API_CONTRACT.md."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import User

DEMO_USERS: list[tuple[str, str, str, str]] = [
    ("k.nguyen@erisarecovery.com", "K. Nguyen", "analyst", "AnalystDemo!1"),
    ("m.chen@erisarecovery.com", "M. Chen", "analyst", "AnalystDemo!1"),
    ("admin@erisarecovery.com", "System Admin", "admin", "AdminDemo!1"),
]


def seed_demo_users(db: Session) -> int:
    """Insert missing demo users idempotently. Returns count of newly created users."""
    created = 0
    for email, full_name, role, raw_password in DEMO_USERS:
        existing = db.scalar(select(User).where(User.email == email))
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
    db.commit()
    return created
