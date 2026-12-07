"""FastAPI application entrypoint."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect

from app.api.admin import router as admin_router
from app.api.activities import router as activities_router
from app.api.ai import router as ai_router
from app.api.auth import router as auth_router
from app.api.claims import router as claims_router
from app.api.comms import router as comms_router
from app.api.dashboard import router as dashboard_router
from app.api.health import router as health_router
from app.api.imports import router as imports_router
from app.api.local import router as local_router
from app.api.payments import router as payments_router
from app.core.config import check_jwt_secret, get_settings
from app.db.session import SessionLocal, engine
from app.middleware.request_id import RequestIDMiddleware
from app.services.seed import seed_demo_users


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Ensure demo users exist when database schema is already initialized."""
    inspector = inspect(engine)
    if inspector.has_table("users"):
        db = SessionLocal()
        try:
            seed_demo_users(db)
        finally:
            db.close()
    yield


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    check_jwt_secret(settings)
    app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID", "X-Local-LLM-Warmup"],
    )
    # Added after CORS so it is the outermost layer: every response (including
    # CORS preflights and errors) carries X-Request-ID.
    app.add_middleware(RequestIDMiddleware)

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(admin_router)
    app.include_router(imports_router)
    app.include_router(claims_router)
    app.include_router(activities_router)
    app.include_router(dashboard_router)
    app.include_router(ai_router)
    app.include_router(comms_router)
    app.include_router(payments_router)
    app.include_router(local_router)
    return app


app = create_app()
