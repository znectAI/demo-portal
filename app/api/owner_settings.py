"""Owner-settings BFF routes (S-013, S-015/S3).

``GET /ui/api/settings`` and ``POST /ui/api/settings`` turn the settings service into
the JSON the O2 screen consumes: the full EX-WEB-16 view for reads, and the updated
view (or the EX-WEB-6 field errors) for saves. ``GET /ui/api/settings/flagged``
(S-015) returns the EX-WEB-4 list of upcoming flagged appointments. All are owner-only
via ``require_role``, which also enforces the matching ``X-CSRF-Token`` header on the
POST (P-ADR-009). Only the api layer imports FastAPI (P-ADR-006 rule 4).
"""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.auth import require_role
from app.config import Settings
from app.mapping.web_ui import (
    to_field_errors_view,
    to_flagged_appointments_view,
    to_settings_command,
    to_settings_view,
)
from app.service import owner_auth, slot_list
from app.service import settings as settings_service

OwnerSession = Annotated[owner_auth.Session, Depends(require_role("owner"))]


class SettingsRequest(BaseModel):
    """The O2 settings form body (camelCase), mapped to the command by EX-WEB-17."""

    timeZone: str
    slotLengthMinutes: int
    businessPhone: str
    businessAddress: str
    notificationEmail: str


def _settings_view(settings: Settings) -> dict:
    """Resolve the three settings reads and map them to the EX-WEB-16 view."""
    view = settings_service.get_settings_view(settings.database_url)
    return to_settings_view(
        settings=view.settings.model_dump() if view.settings is not None else None,
        google_connection=(
            view.google_connection.model_dump() if view.google_connection is not None else None
        ),
        flagged_count=view.flagged_count,
    )


def create_owner_settings_router(settings: Settings) -> APIRouter:
    """Build the owner-settings router exposing GET/POST ``/settings`` and the
    owner-only ``GET /settings/flagged`` list (EX-WEB-4)."""

    router = APIRouter()

    @router.get("/settings")
    def get_settings(_: OwnerSession) -> dict:
        return _settings_view(settings)

    @router.get("/settings/flagged")
    def get_flagged(_: OwnerSession) -> dict:
        now = datetime.now(UTC)
        business = slot_list.get_settings(settings.database_url)
        appointments = settings_service.list_flagged_appointments(settings.database_url, now)
        return to_flagged_appointments_view(
            appointments=[a.model_dump() for a in appointments],
            timezone=business.business_timezone,
        )

    @router.post("/settings")
    def post_settings(payload: SettingsRequest, session: OwnerSession) -> JSONResponse:
        command = settings_service.SettingsCommand(
            **to_settings_command(
                timeZone=payload.timeZone,
                slotLengthMinutes=payload.slotLengthMinutes,
                businessPhone=payload.businessPhone,
                businessAddress=payload.businessAddress,
                notificationEmail=payload.notificationEmail,
            )["settings"]
        )
        try:
            settings_service.update_settings(settings.database_url, session.account_email, command)
        except settings_service.InvalidSettings as exc:
            return JSONResponse(status_code=422, content=to_field_errors_view(exc.errors))

        return JSONResponse(status_code=200, content=_settings_view(settings))

    return router
