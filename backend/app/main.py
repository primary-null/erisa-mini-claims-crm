"""FastAPI application entrypoint."""

import logging
import traceback

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.exceptions import ExceptionMiddleware

from app.api.admin import router as admin_router
from app.api.activities import router as activities_router
from app.api.ai import router as ai_router
from app.api.auth import router as auth_router
from app.api.claims import router as claims_router
from app.api.comms import router as comms_router
from app.api.dashboard import router as dashboard_router
from app.api.health import router as health_router
from app.api.imports import router as imports_router, upload_csv_import
from app.api.local import router as local_router
from app.api.payments import router as payments_router
from app.core.config import check_jwt_secret, get_settings
from app.middleware.request_id import (
    RequestIDMiddleware,
    get_request_id,
    install_request_id_log_factory,
)
from app.services.ai_service import LlmBadGatewayError, LlmUnavailableError, RemoteLlmUnavailableError
from app.services.llm_alloc import LlmAllocError
from app.services.local_runtime import LocalLlmNotConfiguredError, ModelSelectionError
from app.services.login_throttle import LoginThrottle

logger = logging.getLogger(__name__)


def _configure_logging(level: str) -> None:
    install_request_id_log_factory()
    logging.basicConfig(
        level=logging.WARNING,
        format="%(asctime)s %(levelname)s [%(name)s] request_id=%(request_id)s %(message)s",
    )
    logging.getLogger("app").setLevel(level)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    # Uvicorn's access logger includes the query string.
    logging.getLogger("uvicorn.access").disabled = True


async def _unexpected_error(_request: Request, exc: Exception) -> JSONResponse:
    # Exception messages, locals, and source lines can contain sensitive values.
    frames = "\n".join(
        f'  File "{frame.f_code.co_filename}", line {line}, in {frame.f_code.co_name}'
        for frame, line in traceback.walk_tb(exc.__traceback__)
    )
    logger.error("Unhandled %s\nTraceback (most recent call last):\n%s", type(exc).__name__, frames)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal Server Error", "request_id": get_request_id()},
    )


async def _service_error(
    _request: Request,
    exc: LlmUnavailableError | LlmBadGatewayError | LocalLlmNotConfiguredError
    | LlmAllocError | ModelSelectionError,
) -> JSONResponse:
    detail: str | dict = str(exc)
    status_code = 503
    if isinstance(exc, LlmBadGatewayError):
        status_code = 502
    elif isinstance(exc, RemoteLlmUnavailableError):
        detail = exc.to_detail()
    elif isinstance(exc, LlmAllocError):
        status_code, detail = exc.status_code, exc.to_detail()
    elif isinstance(exc, ModelSelectionError):
        status_code, detail = exc.status_code, {"error": exc.message, "code": exc.code}
    return JSONResponse(status_code=status_code, content={"detail": detail})


async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    if request.scope.get("endpoint") is upload_csv_import and any(
        error["type"] == "missing" and error["loc"] == ("body", "files")
        for error in exc.errors()
    ):
        return JSONResponse(status_code=422, content={"detail": "At least one CSV file is required"})
    return await request_validation_exception_handler(request, exc)


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    settings = get_settings()
    _configure_logging(settings.log_level)
    check_jwt_secret(settings)
    # No lifespan DB work: starting the API never writes to the database. Demo users
    # come from `python -m app.cli import-dir ../data` or `seed-demo-users`.
    app = FastAPI(title=settings.app_name, version="0.1.0")
    app.state.login_throttle = LoginThrottle()

    for error in (
        LlmUnavailableError, LlmBadGatewayError, LocalLlmNotConfiguredError,
        LlmAllocError, ModelSelectionError,
    ):
        app.add_exception_handler(error, _service_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    # Handle unexpected errors inside CORS and the request ID context.
    app.add_middleware(ExceptionMiddleware, handlers={Exception: _unexpected_error})
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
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
