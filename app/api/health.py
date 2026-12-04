"""API health endpoints (X1 / NFR-7).

``/health/live`` answers while the process is up and never touches the
database; ``/health/ready`` answers ``200`` when Postgres answers ``SELECT 1``
and ``503`` problem+json (``status``/``title``/``traceId`` only) when it does
not. No secrets, versions or internals appear in either response.
"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import Settings
from app.observability import current_trace_id
from app.service import health


def create_health_router(settings: Settings) -> APIRouter:
    """Build the router with the two X1 health probes."""

    router = APIRouter()

    @router.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/health/ready")
    def ready() -> JSONResponse:
        if health.is_ready(settings.database_url):
            return JSONResponse({"status": "ok"})
        return JSONResponse(
            status_code=503,
            content={
                "status": 503,
                "title": "not ready",
                "traceId": current_trace_id(),
            },
            media_type="application/problem+json",
        )

    return router
