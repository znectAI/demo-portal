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
