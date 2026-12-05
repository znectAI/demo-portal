"""Google Calendar event mapping EX-GCAL-1.

Outbound (P3): ``to_google_event`` turns a canonical appointment into the Google Calendar
API v3 event body the portal creates. The event title is ``Appointment: <customer name>``;
start/end carry the UTC instants as ``%Y-%m-%dT%H:%M:%SZ``; the description holds the
reference, email, phone, note and reminder wording (R-RULE-6) in that fixed order; and a
private extended property ``portalRef`` records the appointment reference so the client can
de-duplicate creates (R-AC-8) and the sync poll can read events back.
"""

from datetime import UTC, datetime
from typing import Any

from app.canonical import Appointment, ReminderChoice

# R-RULE-6: the single reminder's description wording for each choice.
_REMINDER_WORDINGS = {
    ReminderChoice.FIFTEEN_MIN: "15 minutes before",
    ReminderChoice.ONE_HOUR: "1 hour before",
    ReminderChoice.TWENTY_FOUR_HOURS: "24 hours before",
    ReminderChoice.NONE: "No reminder",
}


def _utc_iso(dt: datetime) -> str:
    """Render ``dt`` as its UTC instant in Google's ``%Y-%m-%dT%H:%M:%SZ`` form."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_google_event(appointment: Appointment) -> dict[str, Any]:
    """Map an appointment to its Google Calendar event body (EX-GCAL-1).

    The description's lines are emitted in a fixed order — reference, email, phone (only
    when present), note (only when present), reminder — and always end with the reminder
    wording for ``reminder_choice`` (R-RULE-6).
    """
    description_lines = [
        f"Reference: {appointment.reference}",
        f"Email: {appointment.customer_email}",
    ]
    if appointment.customer_phone:
        description_lines.append(f"Phone: {appointment.customer_phone}")
    if appointment.note:
        description_lines.append(f"Note: {appointment.note}")
    description_lines.append(f"Reminder: {_REMINDER_WORDINGS[appointment.reminder_choice]}")

    return {
        "summary": f"Appointment: {appointment.customer_name}",
        "start": {"dateTime": _utc_iso(appointment.start_time)},
        "end": {"dateTime": _utc_iso(appointment.end_time)},
        "description": "\n".join(description_lines),
        "extendedProperties": {"private": {"portalRef": appointment.reference}},
    }
