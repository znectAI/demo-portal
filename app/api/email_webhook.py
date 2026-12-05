"""Email delivery/bounce webhook (P4): verify the HMAC signature, then apply the event.

``POST /email/webhook`` receives the email service's delivery/bounce report. The handler
verifies ``X-Email-Signature`` — HMAC-SHA256 over the raw request body under the
``email_webhook_signing_secret`` (R-INT-12) — and rejects a missing/invalid signature with
``401`` problem+json. With no signing secret configured it fails closed (``401`` + an error
log) rather than verifying against an empty key (R-SEC-1). A body that is not valid JSON or
not a JSON object is ``400``; a JSON object that maps to no event is ``422``. The event is
applied via ``service.email.apply_delivery_event``: no matching row → ``404``, otherwise
``200 {"status":"ok"}`` (idempotent). Each delivery event is logged under the **original**
trace id the event carries back, under the request's fresh trace (P-ADR-007).
"""

import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.config import Settings
from app.mapping.email_service import email_event_from_json
from app.observability import current_trace_id
from app.service import email as email_service

logger = logging.getLogger("app.api")


def _verify_signature(body: bytes, signature: str | None, secret: str) -> bool:
    """Constant-time check of ``signature`` against HMAC-SHA256(body) under ``secret``.

    An empty ``secret`` (or a missing signature) never verifies — the webhook must not
    authenticate against an empty key.
    """
    if not signature or not secret:
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def create_email_webhook_router(settings: Settings) -> APIRouter:
    """Build the router exposing ``POST /email/webhook``."""
    router = APIRouter()

    @router.post("/email/webhook")
    async def webhook(request: Request) -> JSONResponse:
        body = await request.body()
        signature = request.headers.get("X-Email-Signature")
        secret = settings.email_webhook_signing_secret.get_secret_value()

        # Fail closed (R-SEC-1): with no signing secret configured we cannot authenticate
        # any event, so reject it — never verify against an empty key.
        if not secret:
            logger.error(
                "email webhook received a delivery event with no signing secret configured",
                extra={"layer": "api", "event": "delivery_event", "route": request.url.path},
            )
            return JSONResponse(
                status_code=401,
                media_type="application/problem+json",
                content={
                    "status": 401,
                    "title": "webhook not configured",
                    "traceId": current_trace_id(),
                },
            )

        if not _verify_signature(body, signature, secret):
            return JSONResponse(
                status_code=401,
                media_type="application/problem+json",
                content={
                    "status": 401,
                    "title": "invalid signature",
                    "traceId": current_trace_id(),
                },
            )

        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return JSONResponse(
                status_code=400,
                media_type="application/problem+json",
                content={"status": 400, "title": "malformed JSON body"},
            )

        if not isinstance(data, dict):
            return JSONResponse(
                status_code=400,
                media_type="application/problem+json",
                content={"status": 400, "title": "request body must be a JSON object"},
            )

        try:
            event = email_event_from_json(data)
        except ValueError as exc:
            return JSONResponse(
                status_code=422,
                media_type="application/problem+json",
                content={"status": 422, "title": str(exc)},
            )

        outcome = email_service.apply_delivery_event(settings.database_url, event)

        # P-ADR-007: log under the original trace id the event carries back (not the
        # fresh request trace), so a bounce links to the booking that caused it.
        logger.info(
            "email delivery event %s (%s)",
            event.status.value,
            outcome,
            extra={"trace_id": event.trace_id, "layer": "api", "event": "delivery_event"},
        )

        if outcome == "unknown":
            return JSONResponse(
                status_code=404,
                media_type="application/problem+json",
                content={
                    "status": 404,
                    "title": "unknown trace id",
                    "traceId": current_trace_id(),
                },
            )
        return JSONResponse({"status": "ok"})

    return router
