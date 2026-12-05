"""Email-service mapping: the confirmation email (EX-EMAIL-1) and delivery events.

Outbound (P3): ``to_confirmation_email`` turns a canonical appointment into the email the
transactional service sends, with a plain-text body and an HTML body both rendered in the
business's local time zone and an ``.ics`` attachment that carries the UTC instants
(R-INT-10). Inbound (P4): ``email_event_from_json`` turns the delivery/bounce webhook's JSON
into an ``EmailDeliveryEvent``; a missing ``trace_id`` or an unknown ``type`` raises
``ValueError`` (→ api 422).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from zoneinfo import ZoneInfo

from app.canonical import Appointment


@dataclass(frozen=True)
class Attachment:
    """One email attachment: the ``.ics`` calendar file's name, type and text."""

    name: str
    content_type: str
    content: str


@dataclass(frozen=True)
class ConfirmationEmail:
    """The confirmation email's recipient, subject, bodies and attachment (EX-EMAIL-1)."""

    to: str
    subject: str
    text_body: str
    html_body: str
    attachment: Attachment


class EmailDeliveryStatus(StrEnum):
    """What the email service reports back through its delivery/bounce webhook."""

    DELIVERED = "delivered"
    BOUNCED = "bounced"


@dataclass(frozen=True)
class EmailDeliveryEvent:
    """One delivery or bounce report from the email service."""

    trace_id: str
    status: EmailDeliveryStatus
    recipient: str | None = None
    occurred_at: datetime | None = None


def _local_time(dt: datetime, timezone: str) -> datetime:
    """``dt`` (a UTC instant) rendered in the business time zone."""
    return dt.astimezone(ZoneInfo(timezone))


def _ics_content(appointment: Appointment, business_phone: str) -> str:
    """An ``.ics`` VEVENT: the reference as UID, UTC DTSTART/DTEND, a change/cancel note."""
    start_utc = appointment.start_time.astimezone(UTC)
    end_utc = appointment.end_time.astimezone(UTC)
    dtstart = start_utc.strftime("%Y%m%dT%H%M%SZ")
    dtend = end_utc.strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Booking Portal//EN",
        "BEGIN:VEVENT",
        f"UID:{appointment.reference}",
        f"DTSTART:{dtstart}",
        f"DTEND:{dtend}",
        "SUMMARY:Appointment",
        f"DESCRIPTION:{appointment.reference}. To change or cancel, call {business_phone}.",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
    return "\r\n".join(lines) + "\r\n"


def to_confirmation_email(
    *,
    appointment: Appointment,
    timezone: str,
    business_phone: str,
) -> ConfirmationEmail:
    """Map an appointment to its confirmation email (EX-EMAIL-1).

    The bodies show the start in the business time zone (``%A %-d %B`` / ``%H:%M``,
    time bolded in the HTML), while the ``.ics`` attachment keeps the UTC instant so the
    calendar entry is DST-correct in any client (R-INT-10).
    """
    local = _local_time(appointment.start_time, timezone)
    when = local.strftime("%A %-d %B at %H:%M")
    day_month = local.strftime("%A %-d %B")
    clock = local.strftime("%H:%M")

    return ConfirmationEmail(
        to=appointment.customer_email,
        subject="Your appointment is confirmed",
        text_body=f"Your appointment is on {when}. Reference {appointment.reference}.",
        html_body=(
            f"<p>Your appointment is on {day_month} at <b>{clock}</b>. "
            f"Reference {appointment.reference}.</p>"
        ),
        attachment=Attachment(
            name="appointment.ics",
            content_type="text/calendar",
            content=_ics_content(appointment, business_phone),
        ),
    )


def email_event_from_json(data: Mapping[str, Any]) -> EmailDeliveryEvent:
    """Build an ``EmailDeliveryEvent`` from the webhook's ``{"trace_id","type",...}``.

    A missing/blank ``trace_id`` or a missing/unknown ``type`` raises ``ValueError`` so the
    api maps it to a 422.
    """
    trace_id = data.get("trace_id")
    if not trace_id:
        raise ValueError("email delivery event is missing its trace_id")

    status_raw = data.get("type")
    if not status_raw:
        raise ValueError("email delivery event is missing its type")
    try:
        status = EmailDeliveryStatus(status_raw)
    except ValueError as exc:
        raise ValueError(f"unknown email delivery type {status_raw!r}") from exc

    occurred_at_raw = data.get("occurred_at")
    occurred_at = None if occurred_at_raw is None else datetime.fromisoformat(occurred_at_raw)

    return EmailDeliveryEvent(
        trace_id=trace_id,
        status=status,
        recipient=data.get("recipient"),
        occurred_at=occurred_at,
    )
