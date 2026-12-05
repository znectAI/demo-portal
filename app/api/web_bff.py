"""Customer-facing BFF routes (S-008, S4).

``GET /ui/api/slots`` is the P1 slot-list surface: it reads the seeded ``settings`` row
(S-003), the free/busy intervals from the 5-minute in-memory cache (S-008's store, filled
by S-015's poll and read by S-010's fallback), computes the offerable grid around the
current instant and maps it for the browser via ``to_slot_list_view`` (EX-WEB-1 /
EX-WEB-5). Only the api layer imports FastAPI (P-ADR-006 rule 4).
"""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter

from app.config import Settings
from app.mapping.web_ui import to_slot_list_view
from app.service import slot_list
from app.service.busy_cache import busy_cache


def create_web_bff_router(settings: Settings) -> APIRouter:
    """Build the customer BFF router exposing ``GET /slots``."""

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

    return router
