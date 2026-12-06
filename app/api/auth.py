"""Owner-authentication BFF routes (S-007, S3).

``POST /ui/api/login`` and ``GET /ui/api/session`` turn the owner-auth service into
the JSON (and session cookie) the O1 screen consumes, and ``require_role`` is the
reusable guard for every owner-only surface: a missing/expired session is ``401`` and
an unsafe method without the matching ``X-CSRF-Token`` header is ``403`` (P-ADR-009).
``GET /ui/api/session`` reports ``sessionExpired`` (EX-WEB-15) when a session cookie
was present but rejected, so the web guard can show the notice, and a plain ``401``
when no cookie was sent. Only the api layer imports FastAPI (P-ADR-006 rule 4).
"""

import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.config import Settings
from app.mapping.web_ui import to_login_error_view
from app.observability import current_trace_id
from app.service import owner_auth

# Until S-013 persists the real business time zone, EX-WEB-14's locked message uses
# the spec's example zone (S-007).
_DEFAULT_TIMEZONE = "America/New_York"

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class LoginRequest(BaseModel):
    """The O1 login form body."""

    email: str
    password: str
    code: str


def _session_cookie(session_id: str) -> str:
    """The HttpOnly/Secure/SameSite=Lax session cookie (P-ADR-009)."""
    return f"session={session_id}; HttpOnly; Secure; SameSite=Lax; Path=/"


def _csrf_matches(request: Request, csrf_token: str) -> bool:
    header = request.headers.get("X-CSRF-Token")
    return header is not None and secrets.compare_digest(header, csrf_token)


def require_role(role: str):
    """Build a route dependency that requires a valid session for ``role``.

    Reads the ``session`` cookie → ``owner_auth.get_authenticated_session``; ``401``
    when absent/expired, ``403`` on role mismatch, and ``403`` when an unsafe method
    does not present the matching ``X-CSRF-Token``. The resolved ``Settings`` come
    from ``app.state.settings`` (set by ``app.main.create_app``).
    """

    def dependency(request: Request):
        settings: Settings = request.app.state.settings
        session_id = request.cookies.get("session")
        if not session_id:
            raise HTTPException(status_code=401)

        session = owner_auth.get_authenticated_session(
            settings.database_url, session_id, datetime.now(UTC)
        )
        if session is None:
            raise HTTPException(status_code=401)
        if session.role != role:
            raise HTTPException(status_code=403)
        if request.method in _UNSAFE_METHODS and not _csrf_matches(request, session.csrf_token):
            raise HTTPException(status_code=403)
        return session

    return dependency


def create_auth_router(settings: Settings) -> APIRouter:
    """Build the auth router with the login and session endpoints."""

    router = APIRouter()

    @router.post("/login")
    def login(payload: LoginRequest) -> JSONResponse:
        now = datetime.now(UTC)
        try:
            session_id, csrf_token = owner_auth.login(
                settings.database_url,
                payload.email,
                payload.password,
                payload.code,
                settings.encryption_key.get_secret_value(),
                now,
            )
        except owner_auth.Locked as exc:
            return JSONResponse(
                status_code=401,
                content=to_login_error_view(
                    "locked",
                    locked_until=exc.until,
                    timezone=_DEFAULT_TIMEZONE,
                    trace_id=current_trace_id(),
                ),
            )
        except owner_auth.InvalidCredentials:
            return JSONResponse(status_code=401, content=to_login_error_view("invalid"))

        return JSONResponse(
            status_code=200,
            content={"email": payload.email, "role": "owner", "csrfToken": csrf_token},
            headers={"Set-Cookie": _session_cookie(session_id)},
        )

    @router.get("/session")
    def session(request: Request) -> JSONResponse:
        # The cookie is HttpOnly, so the browser's JS never sees it; the BFF reports
        # "expired" (EX-WEB-15) when a cookie was present but rejected, and a plain
        # 401 when there is no cookie at all (P-ADR-009). The web guard uses the
        # reason to decide whether to show the session-expired notice.
        session_id = request.cookies.get("session")
        if not session_id:
            raise HTTPException(status_code=401)

        session = owner_auth.get_authenticated_session(
            settings.database_url, session_id, datetime.now(UTC)
        )
        if session is None:
            return JSONResponse(status_code=401, content=to_login_error_view("session_expired"))
        if session.role != "owner":
            raise HTTPException(status_code=403)
        return {
            "email": session.account_email,
            "role": session.role,
            "csrfToken": session.csrf_token,
        }

    return router
