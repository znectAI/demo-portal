"""Customer-facing BFF routes (S-008, S4 / S-009, S2).

``GET /ui/api/slots`` is the P1 slot-list surface: it reads the seeded ``settings`` row
(S-003), the free/busy intervals from the 5-minute in-memory cache (S-008's store, filled
by S-015's poll and read by S-010's fallback), computes the offerable grid around the
current instant and maps it for the browser via ``to_slot_list_view`` (EX-WEB-1 /
EX-WEB-5). ``GET /ui/api/booking-form`` is the P2 surface: it turns a chosen slot's
``start``/``end`` (RFC 3339 UTC instants, ``Z`` or ``+00:00``) plus the business time zone
into ``to_booking_form_view`` (EX-WEB-7), rejecting a missing/invalid slot with ``422``
problem+json. Only the api layer imports FastAPI (P-ADR-006 rule 4).
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.config import Settings
from app.mapping.web_ui import to_booking_form_view, to_slot_list_view
from app.service import slot_list
from app.service.busy_cache import busy_cache

_BOOKING_FORM_INVALID = "start and end must be RFC 3339 UTC instants (Z or +00:00)"


def _parse_utc_instant(value: str | None) -> datetime:
    """Parse an RFC 3339 UTC instant, raising ``ValueError`` on anything else.

    Only a timestamp with a zero UTC offset (trailing ``Z`` or ``+00:00``) is accepted;
    a date without a time, garbage, a naive datetime and a non-UTC offset are all
    rejected, matching the endpoint's ``422`` contract.
    """
    if not value:
        raise ValueError(_BOOKING_FORM_INVALID)
    text = value.strip().replace("Z", "+00:00")
    try:
        instant = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(_BOOKING_FORM_INVALID) from exc
    if instant.tzinfo is None or instant.utcoffset() != timedelta(0):
        raise ValueError(_BOOKING_FORM_INVALID)
    return instant.astimezone(UTC)


def create_web_bff_router(settings: Settings) -> APIRouter:
    """Build the customer BFF router exposing ``GET /slots`` and ``GET /booking-form``."""

    router = APIRouter()

    @router.get("/slots")
    def slots() -> dict:
        # ``now`` is the UTC wall clock: the busy cache is stamped and read on the UTC
        # timeline. ``compute_slots`` wants a *local* naive ``now``, so re-express the
        # instant in the business time zone and drop the offset first.
        now = datetime.now(UTC)
        business = slot_list.get_settings(settings.database_url)
        busy = busy_cache.get(now) or []
        local_now = now.astimezone(ZoneInfo(business.business_timezone)).replace(tzinfo=None)

        offered = slot_list.compute_slots(
            timezone=business.business_timezone,
            slot_length_minutes=business.slot_length_minutes,
            now=local_now,
            busy=busy,
        )
        return to_slot_list_view(
            offered,
            timezone=business.business_timezone,
            business_phone=business.business_phone,
        )

    @router.get("/booking-form")
    def booking_form(start: str | None = None, end: str | None = None):
        try:
            slot = slot_list.Slot(
                start_time=_parse_utc_instant(start),
                end_time=_parse_utc_instant(end),
            )
        except ValueError:
            return JSONResponse(
                status_code=422,
                media_type="application/problem+json",
                content={"status": 422, "title": _BOOKING_FORM_INVALID},
            )

        business = slot_list.get_settings(settings.database_url)
        return to_booking_form_view(slot=slot, timezone=business.business_timezone)

    return router
