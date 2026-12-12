"""Composition root: middleware, the 500 handler and the wiring (X1 / P-ADR-007).

``create_app`` is the one place the application is assembled: it resolves the typed
``Settings`` (X5), registers the health router, the traceparent middleware
(P-ADR-007) and the unhandled-exception handler (P-ADR-006). It owns wiring only —
each layer keeps its own responsibility.
"""

import logging
import re
import secrets
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.auth import create_auth_router
from app.api.email_webhook import create_email_webhook_router
from app.api.google_connect import create_google_connect_router
from app.api.health import create_health_router
from app.api.owner_settings import create_owner_settings_router
from app.api.privacy import create_privacy_router
from app.api.web_bff import create_web_bff_router
from app.config import Settings
from app.integrations import senders
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.integrations.google_calendar import (
    GOOGLE_CALENDAR_CHANNEL,
    GoogleCalendarEventSender,
    refresh_access_token,
)
from app.jobs.outbox import register_sender, register_sync
from app.observability import current_trace_id, new_trace
from app.service.booking import load_google_credentials
from app.service.calendar_sync import CalendarSyncHandler

logger = logging.getLogger("app.api")

# W3C traceparent: ``00-<32 hex trace id>-<16 hex span id>-<2 hex flags>``.
_TRACEPARENT_RE = re.compile(
    r"^(?P<version>[0-9a-f]{2})-(?P<trace_id>[0-9a-f]{32})"
    r"-(?P<span_id>[0-9a-f]{16})-(?P<flags>[0-9a-f]{2})$",
    re.IGNORECASE,
)


def _parse_traceparent(header: str | None) -> tuple[str, str] | None:
    """Return ``(trace_id, span_id)`` for a valid inbound ``traceparent``, else ``None``."""
    if not header:
        return None
    match = _TRACEPARENT_RE.fullmatch(header.strip())
    if match is None:
        return None
    if match.group("version") != "00":
        return None
    trace_id = match.group("trace_id")
    span_id = match.group("span_id")
    if trace_id == "0" * 32 or span_id == "0" * 16:
        return None
    return trace_id, span_id


def _new_trace_pair(header: str | None) -> tuple[str, str]:
    """Adopt a valid inbound trace, else start a fresh 32-hex trace / 16-hex span."""
    parsed = _parse_traceparent(header)
    if parsed is not None:
        return parsed
    return secrets.token_hex(16), secrets.token_hex(8)


def _traceparent_header(trace_id: str, span_id: str) -> str:
    """Build the response ``traceparent`` (sampled, so the flags are ``01``)."""
    return f"00-{trace_id}-{span_id}-01"


def _log_request(logger_: logging.Logger, request: Request, status: int, started: float) -> None:
    """Emit the one per-request JSON line (NFR-10), PII masked by the formatter."""
    ms = int((time.perf_counter() - started) * 1000)
    logger_.info(
        "%s %s",
        request.method,
        request.url.path,
        extra={
            "trace_id": current_trace_id(),
            "layer": "api",
            "event": "request",
            "route": request.url.path,
            "status": status,
            "ms": ms,
        },
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. ``Settings()`` is read once when none is passed."""
    resolved = settings if settings is not None else Settings()

    app = FastAPI()
    # The guard dependency (require_role) resolves ``Settings`` from here; routes keep
    # the wiring in one place.
    app.state.settings = resolved
    app.include_router(create_health_router(resolved))
    app.include_router(create_auth_router(resolved), prefix="/ui/api")
    app.include_router(create_web_bff_router(resolved), prefix="/ui/api")
    app.include_router(create_privacy_router(resolved), prefix="/ui/api")
    app.include_router(create_owner_settings_router(resolved), prefix="/ui/api")
    app.include_router(create_google_connect_router(resolved), prefix="/ui/api")
    app.include_router(create_email_webhook_router(resolved))

    # S-005: the email channel's outbox sender (P3), under the provider API key/base URL.
    register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=resolved.email_api_key.get_secret_value(),
            base_url=resolved.email_api_base_url,
            database_url=resolved.database_url,
        ),
    )

    # S-011: the Google channel's outbox sender and sync handler. The access-token
    # callable loads the decrypted refresh token and refreshes it per send; a
    # not-connected connection is a retryable (TemporaryFailure) state so the row stays
    # Pending and the sync handler still drives the owner's 1-hour/final alerts.
    def _google_access_token() -> str:
        creds = load_google_credentials(
            resolved.database_url,
            resolved.encryption_key.get_secret_value(),
        )
        if creds is None:
            raise senders.TemporaryFailure("Google Calendar is not connected")
        return refresh_access_token(
            refresh_token=creds.refresh_token,
            client_id=resolved.google_client_id,
            client_secret=resolved.google_client_secret.get_secret_value(),
        ).access_token

    register_sender(
        GOOGLE_CALENDAR_CHANNEL,
        GoogleCalendarEventSender(get_access_token=_google_access_token),
    )
    register_sync(
        GOOGLE_CALENDAR_CHANNEL,
        CalendarSyncHandler(database_url=resolved.database_url),
    )

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        trace_id, span_id = _new_trace_pair(request.headers.get("traceparent"))
        new_trace(trace_id)

        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            # P-ADR-007 point 3: an unhandled exception is an error worth a look, so
            # log its type, message and traceback at ``error`` level under the trace id.
            logger.error(
                "unhandled exception",
                exc_info=True,
                extra={
                    "trace_id": current_trace_id(),
                    "layer": "api",
                    "event": "error",
                    "route": request.url.path,
                },
            )
            _log_request(logger, request, 500, started)
            raise

        response.headers["traceparent"] = _traceparent_header(trace_id, span_id)
        _log_request(logger, request, response.status_code, started)
        return response

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        # The 500 problem+json carries only the trace id (P-ADR-006); the middleware
        # sets the response ``traceparent`` for requests it returns.
        return JSONResponse(
            status_code=500,
            media_type="application/problem+json",
            content={"traceId": current_trace_id()},
        )

    return app
