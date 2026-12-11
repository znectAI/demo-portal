"""Google Calendar connect/callback BFF routes (S-014, S3).

``GET /ui/api/google-calendar/connect`` 302-redirects to Google's consent screen carrying
the session's CSRF token as ``state`` (503 when unconfigured); ``GET
/ui/api/google-calendar/callback`` exchanges the authorization code, stores the encrypted
connection and 302s to ``/owner/google/callback?result=…`` (``connected`` | ``denied`` |
``error``). Both are owner-only via ``require_role`` (401 missing/expired session, 403
wrong role, P-ADR-009). Google is reached only through the module-level ``authorization_url``
and ``exchange_code`` references, which the tests monkeypatch so no request leaves the
process. Only the api layer imports FastAPI (P-ADR-006 rule 4).
"""

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.auth import require_role
from app.config import Settings
from app.integrations import senders
from app.integrations.google_calendar import authorization_url, exchange_code
from app.service import owner_auth
from app.service.google_connect import connect_google_calendar

OwnerSession = Annotated[owner_auth.Session, Depends(require_role("owner"))]

# The callback's ``result`` values are the contract S-024 renders on the completion page.
_OWNER_CALLBACK_DENIED = "/owner/google/callback?result=denied"
_OWNER_CALLBACK_ERROR = "/owner/google/callback?result=error"
_OWNER_CALLBACK_CONNECTED = "/owner/google/callback?result=connected"


def create_google_connect_router(settings: Settings) -> APIRouter:
    """Build the two Google Calendar connect/callback routes."""

    router = APIRouter()

    @router.get("/google-calendar/connect")
    def connect(session: OwnerSession) -> RedirectResponse:
        # An unconfigured connect (X5: empty client id or redirect URI) is 503, not a
        # redirect to Google with empty OAuth parameters.
        if not settings.google_client_id or not settings.google_redirect_uri:
            return JSONResponse(
                status_code=503,
                content={"status": 503, "title": "Google Calendar connect is not configured."},
            )
        return RedirectResponse(
            authorization_url(
                client_id=settings.google_client_id,
                redirect_uri=settings.google_redirect_uri,
                state=session.csrf_token,
            ),
            status_code=302,
        )

    @router.get("/google-calendar/callback")
    def callback(
        session: OwnerSession,
        code: str | None = None,
        state: str | None = None,
        error: str | None = None,
        scope: str | None = None,
    ) -> RedirectResponse:
        # Google reports the user's consent-screen choice first (access_denied etc.).
        if error is not None:
            return RedirectResponse(_OWNER_CALLBACK_DENIED, status_code=302)

        # P-ADR-009: the ``state`` must round-trip as the session's CSRF token,
        # compared constant-time; a mismatch writes nothing.
        if not state or not secrets.compare_digest(state, session.csrf_token):
            raise HTTPException(status_code=403, detail="Google sign-in did not match the session.")

        if not code:
            raise HTTPException(status_code=422, detail="Missing authorisation code.")

        try:
            token_set = exchange_code(
                code=code,
                redirect_uri=settings.google_redirect_uri,
                client_id=settings.google_client_id,
                client_secret=settings.google_client_secret.get_secret_value(),
            )
        except (senders.TemporaryFailure, senders.PermanentFailure):
            return RedirectResponse(_OWNER_CALLBACK_ERROR, status_code=302)

        # A grant that returns no refresh token cannot power later refreshes.
        if token_set.refresh_token is None:
            return RedirectResponse(_OWNER_CALLBACK_ERROR, status_code=302)

        connect_google_calendar(
            settings.database_url,
            settings.encryption_key.get_secret_value(),
            refresh_token=token_set.refresh_token,
        )
        return RedirectResponse(_OWNER_CALLBACK_CONNECTED, status_code=302)

    return router
