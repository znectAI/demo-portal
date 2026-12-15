"""BFF view-model mappings for the web UI (P-ADR-003).

S-007 adds the owner-login error views (EX-WEB-13/14/15); later stories grow this
module with the slot/booking/settings mappings. Each function turns canonical inputs
into the display-ready camelCase JSON the browser renders — no FastAPI, SQLAlchemy or
domain imports here (P-ADR-006 rule 4).
"""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

_INVALID_MESSAGE = "The email, password or code is not right."
_LOCKED_MESSAGE = "Too many failed attempts. Try again after {time}."
_SESSION_EXPIRED_MESSAGE = (
    "You were logged out after 8 hours without activity. Please log in again."
)

_DEFAULT_TIMEZONE = "America/New_York"

# S-009: the P2 booking-form view model (EX-WEB-7) and shared field-error view (EX-WEB-6).
_NOTE_MAX_LENGTH = 500
_PRIVACY_NOTICE_URL = "/privacy"
_REMINDER_OPTIONS = [
    {"value": "15_min", "label": "15 minutes before", "default": True},
    {"value": "1_hour", "label": "1 hour before", "default": False},
    {"value": "24_hours", "label": "24 hours before", "default": False},
    {"value": "none", "label": "No reminder", "default": False},
]

# Canonical ``(field, code)`` → (form field name, EX-WEB-6 message). Only these pairs map.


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


def _iso_z(value: datetime | str) -> str:
    """Render an instant as an RFC 3339 UTC ``...T..:..:..Z`` string."""
    return _as_aware(value).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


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
    """Map offerable slots to the EX-WEB-22 / EX-WEB-5 view model.

    Slots are duck-typed (``.start_time``/``.end_time`` as aware UTC instants); each
    start is re-expressed in the business ``timezone`` and grouped under its local day
    as ``"Weekday D Month"`` with local ``HH:MM`` times, grouped ascending by day and
    chronologically within a day. Each day also carries its business-local calendar
    ``day`` as ``YYYY-MM-DD`` and the raw UTC bounds in ``slots``, parallel to ``times``
    by index, so P1 can place the day by ``day`` alone and hand ``slots[i]`` to the
    ``times[i]`` button. An empty list renders the EX-WEB-5 empty state (``days: []``
    plus ``noSlots`` with the message and business phone).
    """
    zone = ZoneInfo(timezone)
    days: dict[date, list[tuple[datetime, datetime, str]]] = {}
    for slot in slots:
        start = _as_aware(slot.start_time)
        end = _as_aware(slot.end_time)
        local_start = start.astimezone(zone)
        days.setdefault(local_start.date(), []).append((start, end, local_start.strftime("%H:%M")))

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
            {
                "day": day.isoformat(),
                "date": f"{day:%A} {day.day} {day:%B}",
                "times": [hhmm for _, _, hhmm in sorted(entries, key=lambda row: row[0])],
                "slots": [
                    {"start": _iso_z(start), "end": _iso_z(end)}
                    for start, end, _ in sorted(entries, key=lambda row: row[0])
                ],
            }
            for day, entries in sorted(days.items())
        ]
    }


def to_booking_form_view(*, slot, timezone: str) -> dict:
    """Map a chosen slot to the EX-WEB-7 booking-form view model.

    ``slot`` is duck-typed (``.start_time``/``.end_time`` as aware UTC instants). The
    returned ``slot`` stays the UTC instant; only ``slotLabel`` is re-expressed in the
    business ``timezone`` as ``"Weekday D Month, HH:MM"`` (un-padded day, local time).
    """
    zone = ZoneInfo(timezone)
    local_start = _as_aware(slot.start_time).astimezone(zone)
    return {
        "slot": _iso_z(slot.start_time),
        "slotLabel": f"{local_start:%A} {local_start.day} {local_start:%B}, {local_start:%H:%M}",
        "noteMaxLength": _NOTE_MAX_LENGTH,
        "reminderOptions": _REMINDER_OPTIONS,
        "privacyNoticeUrl": _PRIVACY_NOTICE_URL,
    }


# --- S-010 booking views (EX-WEB-2/3/8/9) and the shared booking-error view ---

_BOOKING_ERROR_KINDS: dict[str, tuple[str, str, str | None]] = {
    "slot_taken": ("slotTaken", "This time was just booked, please pick another.", "slots"),
    "email_limit_reached": (
        "limitReached",
        "You already have 2 upcoming appointments. Please call {phone} to book another.",
        None,
    ),
    "rate_limited": (
        "rateLimited",
        "Too many attempts. Please try again later or call {phone}.",
        None,
    ),
    "captcha_failed": (
        "captchaFailed",
        "We couldn't check that you're not a robot. Please try again or call {phone}.",
        None,
    ),
}


def to_booking_command(
    *,
    name: str,
    email: str,
    phone: str | None,
    note: str | None,
    reminder: str,
    slot: str,
    slot_length_minutes: int = 30,
) -> dict:
    """Map the posted booking form to the EX-WEB-3 canonical command.

    The command derives ``end_time`` from ``slot`` plus ``slot_length_minutes`` (the
    30-minute default), so the UI only ever sends the chosen slot's start instant.
    """
    start = _as_aware(slot)
    return {
        "appointment_command": {
            "customer_name": name,
            "customer_email": email,
            "customer_phone": phone,
            "note": note,
            "reminder_choice": reminder,
            "start_time": _iso_z(start),
            "end_time": _iso_z(start + timedelta(minutes=slot_length_minutes)),
        }
    }


def to_booking_confirmation_view(*, appointment, timezone: str, business_phone: str) -> dict:
    """Map a saved ``appointment`` to the EX-WEB-2 confirmation view model.

    ``appointment`` is duck-typed (``.reference`` / ``.start_time``); the UTC start is
    re-expressed in the business ``timezone`` as ``"Weekday D Month, HH:MM"``.
    """
    local = _as_aware(appointment.start_time).astimezone(ZoneInfo(timezone))
    return {
        "confirmation": {
            "reference": appointment.reference,
            "dateTime": f"{local:%A} {local.day} {local:%B}, {local:%H:%M}",
            "cancelNote": f"To cancel or change, please call {business_phone}",
        }
    }


def to_booking_error_view(*, error: str, business_phone: str, trace_id: str) -> dict:
    """Map a booking outcome to the EX-WEB-8/9/10/11 error view models.

    ``slot_taken`` → EX-WEB-8, ``email_limit_reached`` → EX-WEB-9 (this story),
    ``rate_limited`` → EX-WEB-10 and ``captcha_failed`` → EX-WEB-11 (later stories share
    the function, so its example payloads already map). ``reference`` is the first 8
    characters of ``trace_id``.
    """
    if error not in _BOOKING_ERROR_KINDS:
        raise ValueError(f"unknown booking error: {error!r}")
    kind, message, return_to = _BOOKING_ERROR_KINDS[error]
    return {
        "error": {
            "reference": trace_id[:8],
            "kind": kind,
            "message": message.format(phone=business_phone),
            "returnTo": return_to,
            "keepDetails": True,
        }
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
    ("owner_notification_email", "invalid_email"): (
        "notificationEmail",
        "Enter a valid email address, like name@example.com.",
    ),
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
    tuples. Each defined pair maps byte-for-byte to the form's field name and EX-WEB-6
    message; any other pair is skipped.
    """
    field_errors: dict[str, str] = {}
    for error in errors:
        if isinstance(error, dict):
            field, code = error["field"], error["code"]
        else:
            field, code = error[0], error[1]
        mapped = _FIELD_ERROR_MESSAGES.get((field, code))
        if mapped is not None:
            output_field, message = mapped
            field_errors[output_field] = message
    return {"fieldErrors": field_errors}


# --- S-022 privacy-notice view (EX-WEB-12) ---

_RETENTION_MONTHS = 12


def to_privacy_notice_view(*, business_phone: str, business_address: str) -> dict:
    """Map the S-003 settings contact details to the EX-WEB-12 privacy-notice view.

    ``contact`` passes the business phone/address through verbatim; ``retentionMonths``
    is the fixed 12-month anonymisation deadline (persistence.yaml R-SRC-1), not read
    from the database.
    """
    return {
        "contact": {"phone": business_phone, "address": business_address},
        "retentionMonths": _RETENTION_MONTHS,
    }


# --- S-023 privacy-request views (EX-WEB-18 / EX-WEB-19 / EX-WEB-20) ---

_DELETE_BLOCKED_REASON = (
    "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."
)

# EX-WEB-7 reminder labels reused for the EX-WEB-19 export's ``reminder`` column.
_REMINDER_LABELS: dict[str, str] = {
    "15_min": "15 minutes before",
    "1_hour": "1 hour before",
    "24_hours": "24 hours before",
    "none": "No reminder",
}

_PRIVACY_EXPORT_FILE_NAME = "customer-data.csv"
_PRIVACY_EXPORT_HEADER = [
    "reference",
    "date_time",
    "status",
    "name",
    "email",
    "phone",
    "note",
    "reminder",
    "created",
]


def _or_empty(value: str | None) -> str:
    """Render an optional text cell as ``""`` (EX-WEB-18/19 show ``None`` blank)."""
    return "" if value is None else value


def to_privacy_search_view(
    *,
    email: str,
    now: datetime | str,
    timezone: str,
    appointments,
) -> dict:
    """Map a privacy search to the EX-WEB-18 view model.

    ``appointments`` are canonical ``Appointment.model_dump()`` dicts (snake_case keys);
    their order is preserved. ``now`` (aware UTC) sets the delete gate — an appointment
    is ``upcoming`` while ``Booked`` and its start has not passed — and ``email`` is
    lower-cased for display. ``None`` phone/note cells render as ``""``.
    """
    zone = ZoneInfo(timezone)
    now_utc = _as_aware(now)
    rows = []
    blocked = False
    for appointment in appointments:
        start = _as_aware(appointment["start_time"])
        upcoming = appointment["status"] == "Booked" and start >= now_utc
        blocked = blocked or upcoming
        local = start.astimezone(zone)
        rows.append(
            {
                "reference": appointment["reference"],
                "dateTime": f"{local:%A} {local.day} {local:%B}, {local:%H:%M}",
                "status": str(appointment["status"]),
                "upcoming": upcoming,
                "name": appointment["customer_name"],
                "phone": _or_empty(appointment.get("customer_phone")),
                "note": _or_empty(appointment.get("note")),
            }
        )
    return {
        "email": email.lower(),
        "count": len(rows),
        "appointments": rows,
        "canDelete": not blocked,
        "deleteBlockedReason": _DELETE_BLOCKED_REASON if blocked else None,
    }


def to_privacy_export(*, appointments, timezone: str) -> dict:
    """Map appointments to the EX-WEB-19 CSV view model.

    Returns the fixed header plus one row per appointment holding every stored field,
    with ``date_time``/``created`` rendered as local ``%Y-%m-%d %H:%M`` and ``reminder``
    through the EX-WEB-7 labels. CSV serialisation (and the spreadsheet-formula guard)
    lives in the api layer; this dict is untouched there.
    """
    zone = ZoneInfo(timezone)
    rows = []
    for appointment in appointments:
        start_local = _as_aware(appointment["start_time"]).astimezone(zone)
        created_local = _as_aware(appointment["created_at"]).astimezone(zone)
        rows.append(
            [
                appointment["reference"],
                start_local.strftime("%Y-%m-%d %H:%M"),
                str(appointment["status"]),
                appointment["customer_name"],
                appointment["customer_email"],
                _or_empty(appointment.get("customer_phone")),
                _or_empty(appointment.get("note")),
                _REMINDER_LABELS[str(appointment["reminder_choice"])],
                created_local.strftime("%Y-%m-%d %H:%M"),
            ]
        )
    return {
        "fileName": _PRIVACY_EXPORT_FILE_NAME,
        "header": _PRIVACY_EXPORT_HEADER,
        "rows": rows,
    }


def to_privacy_delete_result_view(
    *,
    email: str,
    anonymised_count: int,
    email_log_deleted: int,
) -> dict:
    """Map a successful delete to the EX-WEB-20 notice view model."""
    return {
        "notice": (
            f"Deleted the personal details on {anonymised_count} appointments and "
            f"{email_log_deleted} sent-email records for {email}."
        )
    }


# --- S-015 flagged-appointments view (EX-WEB-4) ---


def to_flagged_appointments_view(*, appointments, timezone: str) -> dict:
    """Map the upcoming flagged appointments to the EX-WEB-4 view model.

    ``appointments`` is a list of dicts with ``customer_name``, ``customer_phone``,
    ``customer_email`` and ``start_time`` (the canonical ``Appointment.model_dump()`` or
    the spec's plain-input dict). Each row passes the customer's name/phone/email through
    verbatim — ``phone`` as ``""`` when the customer left none — and re-expresses the UTC
    ``start_time`` in the business ``timezone`` as ``"Weekday D Month, HH:MM"``.
    """
    zone = ZoneInfo(timezone)
    rows = []
    for appointment in appointments:
        local = _as_aware(appointment["start_time"]).astimezone(zone)
        rows.append(
            {
                "name": appointment["customer_name"],
                "phone": _or_empty(appointment.get("customer_phone")),
                "email": appointment["customer_email"],
                "dateTime": f"{local:%A} {local.day} {local:%B}, {local:%H:%M}",
            }
        )
    return {"flaggedAppointments": rows}
