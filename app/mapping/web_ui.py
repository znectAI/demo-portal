"""BFF view-model mappings for the web UI (P-ADR-003).

S-007 adds the owner-login error views (EX-WEB-13/14/15); later stories grow this
module with the slot/booking/settings mappings. Each function turns canonical inputs
into the display-ready camelCase JSON the browser renders — no FastAPI, SQLAlchemy or
domain imports here (P-ADR-006 rule 4).
"""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

_INVALID_MESSAGE = "The email, password or code is not right."
_LOCKED_MESSAGE = "Too many failed attempts. Try again after {time}."
_SESSION_EXPIRED_MESSAGE = (
    "You were logged out after 8 hours without activity. Please log in again."
)

_DEFAULT_TIMEZONE = "Europe/Amsterdam"


def _as_aware(value: datetime | str) -> datetime:
    """Normalise a UTC datetime or ISO-8601/Z string to an aware UTC datetime."""
    if isinstance(value, str):
        # RFC 3339 trailing ``Z`` is the one offset ``fromisoformat`` does not accept;
        # normalise it to the equivalent ``+00:00`` first.
        value = value.replace("Z", "+00:00")
        value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value


def _local_hhmm(locked_until: datetime | str, timezone: str) -> str:
    """Render the lock deadline as local ``HH:MM`` in ``timezone``."""
    local = _as_aware(locked_until).astimezone(ZoneInfo(timezone))
    return local.strftime("%H:%M")


def to_login_error_view(
    outcome: str,
    *,
    locked_until: datetime | str | None = None,
    timezone: str = _DEFAULT_TIMEZONE,
    trace_id: str | None = None,
) -> dict:
    """Map a login outcome to the exact EX-WEB-13/14/15 view model.

    ``invalid`` → EX-WEB-13, ``locked`` → EX-WEB-14 (message shows the lock deadline
    as local ``HH:MM`` and ``reference`` = the first 8 chars of ``trace_id``), and
    ``session_expired`` → EX-WEB-15.
    """
    if outcome == "invalid":
        return {"error": {"kind": "invalid", "message": _INVALID_MESSAGE}}
    if outcome == "locked":
        error: dict[str, str] = {
            "kind": "locked",
            "message": _LOCKED_MESSAGE.format(time=_local_hhmm(locked_until, timezone)),
        }
        if trace_id is not None:
            error["reference"] = trace_id[:8]
        return {"error": error}
    if outcome == "session_expired":
        return {"error": {"kind": "sessionExpired", "message": _SESSION_EXPIRED_MESSAGE}}
    raise ValueError(f"unknown login outcome: {outcome!r}")


def to_slot_list_view(
    slots,
    *,
    timezone: str,
    business_phone: str | None = None,
) -> dict:
    """Map offerable slots to the EX-WEB-1 / EX-WEB-5 view model.

    Slots are duck-typed (``.start_time``/``.end_time`` as aware UTC instants); each
    start is re-expressed in the business ``timezone`` and grouped under its local day
    as ``"Weekday D Month"`` with local ``HH:MM`` times, grouped ascending by day and
    chronologically within a day. An empty list renders the EX-WEB-5 empty state
    (``days: []`` plus ``noSlots`` with the message and business phone).
    """
    zone = ZoneInfo(timezone)
    days: dict[date, list[str]] = {}
    for slot in slots:
        local_start = slot.start_time.astimezone(zone)
        days.setdefault(local_start.date(), []).append(local_start.strftime("%H:%M"))

    if not days:
        return {
            "days": [],
            "noSlots": {
                "message": "There are no free times in the next 30 days.",
                "businessPhone": business_phone,
            },
        }

    return {
        "days": [
            {"date": f"{day:%A} {day.day} {day:%B}", "times": sorted(times)}
            for day, times in sorted(days.items())
        ]
    }


# --- S-013 settings views (EX-WEB-16 / EX-WEB-17) and shared field errors (EX-WEB-6) ---

_RECONNECT_GOOGLE_MESSAGE = (
    "Google Calendar is disconnected, so new bookings can't reach it. Reconnect it."
)

_SLOT_LENGTH_OPTIONS = [15, 30, 45, 60]
_DEFAULT_SLOT_LENGTH = 30

_FIELD_ERROR_MESSAGES: dict[tuple[str, str], tuple[str, str]] = {
    ("customer_name", "length"): ("name", "Enter a name of 2 to 100 characters."),
    ("customer_email", "invalid_email"): (
        "email",
        "Enter a valid email address, like name@example.com.",
    ),
    ("note", "too_long"): ("note", "Keep the note to 500 characters or fewer."),
    ("slot_length_minutes", "invalid"): (
        "slotLengthMinutes",
        "Choose an appointment length of 15, 30, 45 or 60 minutes.",
    ),
    ("business_timezone", "invalid"): ("timeZone", "Choose a valid time zone."),
}


def to_settings_view(*, settings, google_connection, flagged_count) -> dict:
    """Map the three settings reads to the EX-WEB-16 view model.

    ``settings`` and ``google_connection`` are the canonical models' ``.model_dump()``
    dicts (or ``None``); ``flagged_count`` is the upcoming-flagged appointment count.
    ``banner`` is the reconnect call-to-action whenever a connection row exists but is
    not ``connected``; a missing row renders the "not connected" connect state.
    """
    banner = None
    google = {"status": "Not connected", "calendar": "", "action": "Connect"}
    if google_connection is not None:
        connected = google_connection.get("connection_status") == "connected"
        google = {
            "status": "Connected" if connected else "Disconnected",
            "calendar": google_connection.get("calendar_id", ""),
            "action": "Reconnect",
        }
        if not connected:
            banner = {"kind": "reconnectGoogle", "message": _RECONNECT_GOOGLE_MESSAGE}

    if settings is None:
        settings_view = {
            "timeZone": "",
            "timeZoneLocked": False,
            "slotLengthMinutes": _DEFAULT_SLOT_LENGTH,
            "slotLengthOptions": list(_SLOT_LENGTH_OPTIONS),
            "businessPhone": "",
            "businessAddress": "",
            "notificationEmail": "",
        }
    else:
        settings_view = {
            "timeZone": settings["business_timezone"],
            "timeZoneLocked": True,
            "slotLengthMinutes": settings["slot_length_minutes"],
            "slotLengthOptions": list(_SLOT_LENGTH_OPTIONS),
            "businessPhone": settings["business_phone"],
            "businessAddress": settings["business_address"],
            "notificationEmail": settings["owner_notification_email"],
        }

    return {
        "banner": banner,
        "google": google,
        "settings": settings_view,
        "flaggedCount": flagged_count,
    }


def to_settings_command(
    *,
    timeZone: str,
    slotLengthMinutes: int,
    businessPhone: str,
    businessAddress: str,
    notificationEmail: str,
) -> dict:
    """Map the posted settings form to the EX-WEB-17 canonical command."""
    return {
        "settings": {
            "business_timezone": timeZone,
            "slot_length_minutes": slotLengthMinutes,
            "business_phone": businessPhone,
            "business_address": businessAddress,
            "owner_notification_email": notificationEmail,
        }
    }


def to_field_errors_view(errors) -> dict:
    """Map ``(field, code)`` validation pairs to the EX-WEB-6 ``fieldErrors`` view.

    Accepts the canonical dicts (``{"field": ..., "code": ...}``) or ``(field, code)``
    tuples; unknown pairs raise ``KeyError`` rather than silently dropping feedback.
    """
    field_errors: dict[str, str] = {}
    for error in errors:
        if isinstance(error, dict):
            field, code = error["field"], error["code"]
        else:
            field, code = error[0], error[1]
        output_field, message = _FIELD_ERROR_MESSAGES[(field, code)]
        field_errors[output_field] = message
    return {"fieldErrors": field_errors}
