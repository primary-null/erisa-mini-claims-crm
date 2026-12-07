"""Authentication endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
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
    RegisterRequest,
    UserOut,
)
from app.services.audit import record_audit_log
from app.services.llm_alloc import (
    LlmAllocError,
    alloc_out_for_user,
    audit_details,
    set_self_primary,
)
from app.services.desk_policy import get_plan_payload

router = APIRouter(prefix="/api/auth", tags=["auth"])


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
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Authenticate user with Argon2 password check and issue HttpOnly JWT cookie."""
    normalized_email = payload.email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email, User.is_active.is_(True)))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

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


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegisterRequest,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthResponse:
    """Create an analyst desk account and sign them in."""
    email = payload.email.strip().lower()
    name = payload.full_name.strip()
    if not name:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Name is required.")
    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with that email already exists.",
        )

    user = User(
        email=email,
        full_name=name,
        role="analyst",
        password_hash=hash_password(payload.password),
        is_active=True,
    )
    db.add(user)
    db.flush()
    issue_session_cookie(response, user, settings)
    record_audit_log(
        db,
        user_id=user.id,
        action="auth.register",
        entity_type="user",
        entity_id=user.id,
        details={"role": user.role},
    )
    db.commit()
    db.refresh(user)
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
    """Save the signed-in user's default split-desk pairing and/or own primary model.

    Horsepower is admin-only: an ``llm_alloc.horsepower`` that differs from the
    current grant is 403.
    """
    if "llm_alloc" in payload.model_fields_set and payload.llm_alloc is not None:
        try:
            view = set_self_primary(db, settings, user_id=current_user.id, payload=payload.llm_alloc)
        except LlmAllocError as exc:
            db.rollback()
            raise HTTPException(status_code=exc.status_code, detail=exc.to_detail()) from exc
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
    db.commit()
    db.refresh(current_user)
    return auth_envelope(current_user, db)
