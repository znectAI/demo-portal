"""Privacy BFF routes — ``GET /ui/api/privacy`` (S-022) and the owner requests (S-023).

The P5 privacy-notice surface is anonymous (no ``require_role``, no session/CSRF), so a
customer can open it without logging in. It reads the seeded S-003 ``settings`` row and
returns EX-WEB-12's view model — the business phone/address plus the constant 12-month
retention. A missing settings row surfaces as the existing ``500`` problem+json, the same
shape ``/slots`` and ``/booking-form`` already return.

S-023 adds the owner-only O3 surface on the same ``/privacy`` path: ``GET
/privacy/search`` (EX-WEB-18), ``GET /privacy/export`` (EX-WEB-19, serialised to CSV here)
and ``POST /privacy/delete`` (EX-WEB-20). Each is guarded by ``require_role("owner")`` —
``401`` without a session and, on the POST delete, ``403`` without the matching
``X-CSRF-Token`` — and every error is ``problem+json`` (RFC 9457:
``status``/``title``). Only the api layer imports FastAPI (P-ADR-006 rule 4).
"""

import csv
import io
import re
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from app.api.auth import require_role
from app.config import Settings
from app.mapping.web_ui import (
    to_privacy_delete_result_view,
    to_privacy_export,
    to_privacy_notice_view,
    to_privacy_search_view,
)
from app.service import owner_auth, slot_list
from app.service import privacy as privacy_service

_EMAIL_REQUIRED = "email is required"
_CSV_FILE_NAME = "customer-data.csv"
_CSV_MEDIA_TYPE = "text/csv; charset=utf-8"

# A spreadsheet-formula injection guard (UC-007.AC3): cells whose first character is one
# of these are prefixed with a ``'`` before they reach the CSV — except a ``+``-led cell
# that is a plain phone number (``+1 (555) 123-4567`` style).
_FORMULA_LEADERS = ("=", "+", "-", "@", "\t", "\r")
_PLAIN_PHONE = re.compile(r"\+\d[\d\s().-]*\Z")

OwnerSession = Annotated[owner_auth.Session, Depends(require_role("owner"))]


class PrivacyDeleteRequest(BaseModel):
    """The O3 delete body — just the customer's email address."""

    email: str | None = None


def _problem(status: int, title: str) -> JSONResponse:
    """Build an RFC 9457 problem+json response (``status``/``title``)."""
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={"status": status, "title": title},
    )


def _neutralise_csv_cell(value: str) -> str:
    """Prefix a spreadsheet-injection guard to a formula-led cell.

    ``=``, ``+``, ``-``, ``@``, tab and CR led cells get a leading ``'`` so a name or
    note can't become a formula; the only exception is a ``+``-led plain phone number
    (``+1 (555) 123-4567``), which is left untouched. Empty cells are returned as-is.
    """
    if not value or value[0] not in _FORMULA_LEADERS:
        return value
    if value[0] == "+" and _PLAIN_PHONE.fullmatch(value):
        return value
    return "'" + value


def _render_csv(header: list[str], rows: list[list[str]]) -> str:
    """Serialize the EX-WEB-19 dict to CSV, neutralising every data cell.

    The fixed ``header`` row is written verbatim (never prefixed); each data cell passes
    through ``_neutralise_csv_cell``. The EX-WEB-19 dict itself is left untouched.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)
    for row in rows:
        writer.writerow([_neutralise_csv_cell(cell) for cell in row])
    return buffer.getvalue()


def _required_email(email: str | None) -> str:
    """Return the trimmed email, or ``""`` for a missing/blank value (caller turns it
    into a 422)."""
    return (email or "").strip()


def create_privacy_router(settings: Settings) -> APIRouter:
    """Build the public privacy-notice router exposing ``GET /privacy``."""

    router = APIRouter()

    @router.get("/privacy")
    def privacy() -> dict:
        business = slot_list.get_settings(settings.database_url)
        return to_privacy_notice_view(
            business_phone=business.business_phone,
            business_address=business.business_address,
        )

    return router


def create_privacy_requests_router(settings: Settings) -> APIRouter:
    """Build the owner-only requests router: search, export and delete."""

    router = APIRouter()

    @router.get("/privacy/search")
    def search(email: str | None = None, session: OwnerSession = None):
        value = _required_email(email)
        if not value:
            return _problem(422, _EMAIL_REQUIRED)

        now = datetime.now(UTC)
        business = slot_list.get_settings(settings.database_url)
        result = privacy_service.search(settings.database_url, value, session.account_email, now)
        return to_privacy_search_view(
            email=value,
            now=now,
            timezone=business.business_timezone,
            appointments=[a.model_dump() for a in result.appointments],
        )

    @router.get("/privacy/export")
    def export(email: str | None = None, session: OwnerSession = None) -> Response:
        value = _required_email(email)
        if not value:
            return _problem(422, _EMAIL_REQUIRED)

        business = slot_list.get_settings(settings.database_url)
        appointments = privacy_service.export_appointments(
            settings.database_url, value, session.account_email
        )
        view = to_privacy_export(
            appointments=[a.model_dump() for a in appointments],
            timezone=business.business_timezone,
        )
        return Response(
            content=_render_csv(view["header"], view["rows"]),
            status_code=200,
            media_type=_CSV_MEDIA_TYPE,
            headers={"Content-Disposition": f'attachment; filename="{_CSV_FILE_NAME}"'},
        )

    @router.post("/privacy/delete")
    def delete(payload: PrivacyDeleteRequest, session: OwnerSession = None):
        value = _required_email(payload.email)
        if not value:
            return _problem(422, _EMAIL_REQUIRED)

        try:
            result = privacy_service.delete(
                settings.database_url, value, session.account_email, datetime.now(UTC)
            )
        except privacy_service.DeleteBlocked as exc:
            return _problem(422, str(exc))

        return to_privacy_delete_result_view(
            email=value,
            anonymised_count=result.anonymised_count,
            email_log_deleted=result.email_log_deleted,
        )

    return router
