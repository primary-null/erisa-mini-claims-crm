"""Authentication endpoints."""

from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import Settings, get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.db.session import get_db
from app.models.user import User
from app.schemas.auth import (
    AuthResponse,
    DeskPlanOut,
    LoginRequest,
    MeUpdate,
    UserOut,
)
from app.services.audit import record_audit_log
from app.services.login_throttle import LoginThrottle
from app.services.llm_alloc import (
    alloc_out_for_user,
    audit_details,
    set_self_primary,
)
from app.services.desk_policy import get_plan_payload

router = APIRouter(prefix="/api/auth", tags=["auth"])


@lru_cache
def _dummy_password_hash() -> str:
    """Valid Argon2 hash verified when the email is unknown, so timing does not reveal it."""
    return hash_password("not-a-real-password")


def _client_key(request: Request) -> str:
    # Direct peer address only: X-Forwarded-For is client-controlled and would let an
    # attacker mint a fresh throttle bucket per request.
    return request.client.host if request.client else "unknown"


def _plan_out(db: Session) -> DeskPlanOut:
    return DeskPlanOut.model_validate(get_plan_payload(db))


def issue_session_cookie(response: Response, user: User, settings: Settings) -> None:
    token = create_access_token(user_id=user.id, role=user.role, settings=settings)
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )


def auth_envelope(user: User, db: Session) -> AuthResponse:
    user_out = UserOut.model_validate(user)
    user_out.llm_alloc = alloc_out_for_user(db, user.id)
    return AuthResponse(user=user_out, plan=_plan_out(db))


@router.post("/login", response_model=AuthResponse)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Authenticate user with Argon2 password check and issue HttpOnly JWT cookie.

    After 5 failed attempts for the same email from the same address within 15
    minutes, further attempts get 429 until the window passes.
    """
    throttle: LoginThrottle = request.app.state.login_throttle
    normalized_email = payload.email.strip().lower()
    client = _client_key(request)

    retry_after = throttle.retry_after(normalized_email, client)
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-in attempts. Try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    user = db.scalar(select(User).where(User.email == normalized_email, User.is_active.is_(True)))
    # Always run one Argon2 verification, even for an unknown email.
    password_ok = verify_password(
        payload.password, user.password_hash if user is not None else _dummy_password_hash()
    )
    if user is None or not password_ok:
        throttle.record_failure(normalized_email, client)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    throttle.reset(normalized_email, client)
    issue_session_cookie(response, user, settings)
    record_audit_log(
        db,
        user_id=user.id,
        action="auth.login",
        entity_type="user",
        entity_id=user.id,
        details={"role": user.role},
    )
    db.commit()
    return auth_envelope(user, db)


@router.post("/logout")
def logout(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Clear the HttpOnly authentication cookie."""
    response.delete_cookie(key=settings.cookie_name, path="/", samesite="lax")
    record_audit_log(
        db,
        user_id=current_user.id,
        action="auth.logout",
        entity_type="user",
        entity_id=current_user.id,
    )
    db.commit()
    return {"ok": True}


@router.get("/me", response_model=AuthResponse)
def get_me(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Return the authenticated user profile and desk plan."""
    return auth_envelope(current_user, db)


@router.patch("/me", response_model=AuthResponse)
def patch_me(
    payload: MeUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Save the signed-in user's split-desk pairing, own primary model and/or guide progress.

    Horsepower is admin-only: an ``llm_alloc.horsepower`` that differs from the
    current grant is 403.
    """
    if "llm_alloc" in payload.model_fields_set and payload.llm_alloc is not None:
        try:
            view = set_self_primary(db, settings, user_id=current_user.id, payload=payload.llm_alloc)
        except OperationalError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail={
                    "error": "LLM allocation is not migrated; run `alembic upgrade head` in backend/.",
                    "code": "alloc_unmigrated",
                },
            ) from exc
        record_audit_log(
            db,
            user_id=current_user.id,
            action="llm.alloc",
            entity_type="user",
            entity_id=current_user.id,
            details=audit_details(current_user.id, view),
        )

    if "desk_layout" in payload.model_fields_set:
        layout = payload.desk_layout.model_dump() if payload.desk_layout is not None else None
        current_user.desk_layout = layout
        record_audit_log(
            db,
            user_id=current_user.id,
            action="auth.update_desk_layout",
            entity_type="user",
            entity_id=current_user.id,
            details=layout or {"left": None, "right": None},
        )

    if "guide" in payload.model_fields_set:
        # UI progress only (which tips were shown), so it is not audited.
        current_user.guide = payload.guide.model_dump() if payload.guide is not None else None
    db.commit()
    db.refresh(current_user)
    return auth_envelope(current_user, db)
