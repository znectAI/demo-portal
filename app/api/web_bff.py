"""Customer-facing BFF routes (S-008, S4 / S-009, S2 / S-010, S5).

``GET /ui/api/slots`` is the P1 slot-list surface: it reads the seeded ``settings`` row
(S-003), the free/busy intervals from the 5-minute database-backed cache (S-008's store, filled
by S-015's poll and read by S-010's fallback), merges the already-Booked appointments
(S-010) and computes the offerable grid around the current instant, mapped for the browser
via ``to_slot_list_view`` (EX-WEB-22 / EX-WEB-5). ``GET /ui/api/booking-form`` is the P2
surface: it turns a chosen slot's ``start``/``end`` (RFC 3339 UTC instants, ``Z`` or
``+00:00``) plus the business time zone into ``to_booking_form_view`` (EX-WEB-7), rejecting
a missing/invalid slot with ``422`` problem+json.

``POST /ui/api/bookings`` is the P2 confirm command: it rate-limits booking attempts per IP
and verifies the Turnstile ``captchaToken`` before the command is built (S-012), re-checks the
slot is still free under the AC9 Google free/busy re-check with the cached-interval fallback,
runs the booking command, maps its outcomes to the EX-WEB-2/6/8/9/10/11 views, and dispatches
the confirmation email row immediately via the outbox's ``send_now`` (AC14). Only the api
layer imports FastAPI (P-ADR-006 rule 4).
"""

from datetime import UTC, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.api.rate_limit import booking_rate_limiter
from app.canonical.enums import ReminderChoice
from app.config import Settings
from app.integrations import google_calendar as gcal
from app.integrations import turnstile
from app.jobs.outbox import send_now
from app.mapping.web_ui import (
    to_booking_confirmation_view,
    to_booking_error_view,
    to_booking_form_view,
    to_field_errors_view,
    to_slot_list_view,
)
from app.observability import current_trace_id
from app.service import slot_list
from app.service.booking import (
    BookingCommand,
    BookingInvalidError,
    EmailLimitReachedError,
    SlotTakenError,
    SlotUnavailableError,
    book,
    load_google_credentials,
)
from app.service.busy_cache import BusyTimeCache

_BOOKING_FORM_INVALID = "start and end must be RFC 3339 UTC instants (Z or +00:00)"
_BOOKING_SLOT_INVALID = "slot must be an RFC 3339 UTC instant (Z or +00:00)"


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


class BookingRequest(BaseModel):
    """The P3 booking form body; ``captchaToken`` carries the Turnstile response (S-012)."""

    name: str
    email: str
    phone: str | None = None
    note: str | None = None
    reminder: Literal["15_min", "1_hour", "24_hours", "none"]
    slot: str
    captchaToken: str | None = None


def _rechecked_busy(settings: Settings, start: datetime, slot_end: datetime, now: datetime) -> list:
    """Return the busy intervals for the confirm re-check (UC-001.AC9).

    The ≤5-minute cache is the baseline and the fallback. When Google Calendar is
    connected, refresh the access token and re-check free/busy, both under the 3-second
    timeout; a disconnected/undecryptable token or any token/freebusy failure keeps the
    cached intervals so Confirm never blocks or 500s on Google.
    """
    cached = BusyTimeCache(settings.database_url).get(now) or []
    creds = load_google_credentials(
        settings.database_url, settings.encryption_key.get_secret_value()
    )
    if creds is None:
        return cached

    token = gcal.recheck_access_token(
        refresh_token=creds.refresh_token,
        client_id=settings.google_client_id,
        client_secret=settings.google_client_secret.get_secret_value(),
    )
    if token is None:
        return cached
    return gcal.recheck_freebusy(
        calendar_id=creds.calendar_id,
        access_token=token,
        time_min=start,
        time_max=slot_end,
        cached=cached,
    )


def create_web_bff_router(settings: Settings) -> APIRouter:
    """Build the customer BFF router exposing slots, the form and the booking command."""

    router = APIRouter()

    @router.get("/slots")
    def slots() -> dict:
        # ``now`` is the UTC wall clock: the busy cache is stamped and read on the UTC
        # timeline. ``list_slots`` wants a *local* naive ``now``, so re-express the
        # instant in the business time zone and drop the offset first. Booked slots are
        # merged into the busy filter inside ``list_slots`` (UC-001.AC2/AC5).
        now = datetime.now(UTC)
        business = slot_list.get_settings(settings.database_url)
        busy = BusyTimeCache(settings.database_url).get(now) or []
        local_now = now.astimezone(ZoneInfo(business.business_timezone)).replace(tzinfo=None)

        offered = slot_list.list_slots(settings.database_url, local_now, busy)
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

    @router.post("/bookings")
    def create_booking(payload: BookingRequest, request: Request) -> JSONResponse:
        """Confirm a booking (P2): rate-limit and CAPTCHA checks, command, dispatch email."""
        now = datetime.now(UTC)
        business = slot_list.get_settings(settings.database_url)
        phone = business.business_phone

        # S-012 AC12 (EX-WEB-10): at most 10 booking attempts per IP per hour, before
        # the command is built or Google is queried (NFR-9).
        ip = request.client.host if request.client is not None else "unknown"
        if not booking_rate_limiter.attempt(ip, now):
            return JSONResponse(
                status_code=422,
                content=to_booking_error_view(
                    error="rate_limited", business_phone=phone, trace_id=current_trace_id()
                ),
            )

        # S-012 AC12 (EX-WEB-11): verify the Turnstile token before mapping the command.
        # An empty secret (local dev / CI) skips verification entirely.
        secret = settings.turnstile_secret_key.get_secret_value()
        if secret:
            token = payload.captchaToken
            if not token or not turnstile.verify_token(token=token, secret=secret):
                return JSONResponse(
                    status_code=422,
                    content=to_booking_error_view(
                        error="captcha_failed", business_phone=phone, trace_id=current_trace_id()
                    ),
                )

        try:
            start = _parse_utc_instant(payload.slot)
        except ValueError:
            return JSONResponse(
                status_code=422,
                media_type="application/problem+json",
                content={"status": 422, "title": _BOOKING_SLOT_INVALID},
            )

        command = BookingCommand(
            customer_name=payload.name,
            customer_email=payload.email,
            customer_phone=payload.phone,
            note=payload.note,
            reminder_choice=ReminderChoice(payload.reminder),
            start_time=start,
        )

        # The confirm re-check: the cached busy data, or a fresh Google free/busy read
        # when connected (AC9).
        busy = _rechecked_busy(
            settings,
            start,
            start + timedelta(minutes=business.slot_length_minutes),
            now,
        )

        try:
            result = book(settings.database_url, command, now, busy=busy)
        except BookingInvalidError as exc:
            return JSONResponse(status_code=422, content=to_field_errors_view(exc.errors))
        except EmailLimitReachedError:
            return JSONResponse(
                status_code=422,
                content=to_booking_error_view(
                    error="email_limit_reached", business_phone=phone, trace_id=current_trace_id()
                ),
            )
        except SlotTakenError:
            return JSONResponse(
                status_code=409,
                content=to_booking_error_view(
                    error="slot_taken", business_phone=phone, trace_id=current_trace_id()
                ),
            )
        except SlotUnavailableError:
            return JSONResponse(
                status_code=422,
                media_type="application/problem+json",
                content={"status": 422, "title": "This time is no longer available."},
            )

        # AC14: dispatch the confirmation email row immediately (best-effort; never
        # raises). The Google event row stays pending for S-011's sender.
        send_now(settings.database_url, now, [result.email_outbox_id])

        return JSONResponse(
            status_code=201,
            content=to_booking_confirmation_view(
                appointment=result.appointment,
                timezone=business.business_timezone,
                business_phone=phone,
            ),
        )

    return router
