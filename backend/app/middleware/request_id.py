"""Request ID middleware.

Echoes a safe inbound ``X-Request-ID`` or generates a uuid4, sets it on every
HTTP response, and binds it to a ``contextvars.ContextVar`` so log records carry
``record.request_id``. Only the id is bound — never request bodies, headers,
cookies, notes, patient refs, JWTs, or LLM keys.
"""

from __future__ import annotations

import logging
import re
import uuid
from contextvars import ContextVar
from time import perf_counter

from starlette.types import ASGIApp, Message, Receive, Scope, Send

REQUEST_ID_HEADER = "X-Request-ID"
_HEADER_KEY = b"x-request-id"
_MAX_LEN = 128
# Visible ASCII only: no spaces, control chars, CR/LF, or non-ASCII.
_SAFE_TOKEN = re.compile(r"[\x21-\x7e]{1,%d}" % _MAX_LEN)

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
access_logger = logging.getLogger("app.access")


def get_request_id() -> str | None:
    """Return the request id bound to the current context, if any."""
    return request_id_var.get()


def is_safe_request_id(value: str | None) -> bool:
    """True when ``value`` is a printable, space-free token of at most 128 chars."""
    return bool(value) and _SAFE_TOKEN.fullmatch(value) is not None


def resolve_request_id(inbound: str | None) -> str:
    """Echo a safe inbound id, otherwise generate a fresh uuid4."""
    if inbound is not None and is_safe_request_id(inbound):
        return inbound
    return str(uuid.uuid4())


_factory_installed = False


def install_request_id_log_factory() -> None:
    """Attach ``request_id`` to every LogRecord (``"-"`` outside a request).

    Idempotent. Uses the record factory so any handler/formatter can reference
    ``%(request_id)s`` without per-handler filter wiring.
    """
    global _factory_installed
    if _factory_installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        if not hasattr(record, "request_id"):
            record.request_id = request_id_var.get() or "-"
        return record

    logging.setLogRecordFactory(factory)
    _factory_installed = True


class RequestIDMiddleware:
    """Pure ASGI middleware (keeps contextvars visible to downstream handlers)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        install_request_id_log_factory()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        inbound: str | None = None
        for key, value in scope.get("headers") or []:
            if key.lower() == _HEADER_KEY:
                inbound = value.decode("latin-1")
                break
        request_id = resolve_request_id(inbound)
        started = perf_counter()
        status_code = 500

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                headers = [
                    (k, v)
                    for k, v in message.get("headers") or []
                    if k.lower() != _HEADER_KEY
                ]
                headers.append((_HEADER_KEY, request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        token = request_id_var.set(request_id)
        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            try:
                # A route template avoids logging identifiers or arbitrary unmatched paths.
                path = getattr(scope.get("route"), "path", "<unmatched>")
                access_logger.info(
                    "%s %s status=%d duration_ms=%.2f",
                    scope["method"], path, status_code, (perf_counter() - started) * 1000,
                )
            finally:
                request_id_var.reset(token)
