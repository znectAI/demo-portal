"""Public privacy-notice BFF route (S-022) — ``GET /ui/api/privacy``.

The P5 privacy-notice surface is anonymous (no ``require_role``, no session/CSRF), so a
customer can open it without logging in. It reads the seeded S-003 ``settings`` row and
returns EX-WEB-12's view model — the business phone/address plus the constant 12-month
retention. A missing settings row surfaces as the existing ``500`` problem+json, the same
shape ``/slots`` and ``/booking-form`` already return. Only the api layer imports FastAPI
(P-ADR-006 rule 4).
"""

from fastapi import APIRouter

from app.config import Settings
from app.mapping.web_ui import to_privacy_notice_view
from app.service import slot_list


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
