"""Email-service mapping: confirmation, daily update (EX-EMAIL-1), delivery events and
the Google sync alert.

Outbound (P3): ``to_confirmation_email`` turns a canonical appointment into the email the
transactional service sends, with a plain-text body and an HTML body both rendered in the
business's local time zone and an ``.ics`` attachment that carries the UTC instants
(R-INT-10); ``to_daily_update_email`` maps the daily summary counts to the owner's update
email (UC-003); ``to_google_sync_alert_email`` maps the owner's Google sync "hour" and
"final" failure alerts, naming the reference and trace id (UC-001.AC8). Inbound (P4):
``email_event_from_json`` turns the delivery/bounce webhook's JSON into an
``EmailDeliveryEvent``; a missing ``trace_id`` or an unknown ``type`` raises ``ValueError``
(→ api 422).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Literal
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


@dataclass(frozen=True)
class DailyUpdateEmail:
    """The daily-update email's recipient, subject and English bodies (UC-003)."""

    to: str
    subject: str
    text_body: str
    html_body: str


@dataclass(frozen=True)
class AlertEmail:
    """One owner alert email: recipient, subject and bodies (UC-001.AC8)."""

    to: str
    subject: str
    text_body: str
    html_body: str


@dataclass(frozen=True)
class ReminderEmail:
    """The reminder email's recipient, subject and English bodies (UC-002)."""

    to: str
    subject: str
    text_body: str
    html_body: str


GoogleSyncAlertStage = Literal["hour", "final"]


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


def to_reminder_email(
    *,
    appointment: Appointment,
    timezone: str,
    business_phone: str,
    business_address: str,
) -> ReminderEmail:
    """Map an appointment to its reminder email (UC-002).

    The bodies show the start in the business time zone (the same ``%A %-d %B at %H:%M``
    shape as the confirmation) and name the business address, the business phone and the
    reference, so the customer knows where and when to attend.
    """
    local = _local_time(appointment.start_time, timezone)
    when = local.strftime("%A %-d %B at %H:%M")
    day_month = local.strftime("%A %-d %B")
    clock = local.strftime("%H:%M")

    return ReminderEmail(
        to=appointment.customer_email,
        subject="Your appointment reminder",
        text_body=(
            f"Your appointment is on {when}.\n"
            f"Location: {business_address}.\n"
            f"Questions? Call {business_phone}.\n"
            f"Reference {appointment.reference}."
        ),
        html_body=(
            f"<p>Your appointment is on {day_month} at <b>{clock}</b>.</p>"
            f"<p>Location: {business_address}.</p>"
            f"<p>Questions? Call {business_phone}.</p>"
            f"<p>Reference {appointment.reference}.</p>"
        ),
    )


def to_daily_update_email(
    *,
    owner_email: str,
    date_label: str,
    booked: int,
    cancelled: int,
    seven_day_average: float,
    scheduled_today: int,
) -> DailyUpdateEmail:
    """Map the daily summary counts to the owner's update email (UC-003).

    The subject names the previous local day as the caller rendered it (``%A %-d %B``);
    both bodies carry the four numbers UC-003's Data section lists — booked yesterday,
    cancelled, the one-decimal 7-day average and today's scheduled — so an empty day still
    sends 0.
    """
    subject = f"Daily booking update — {date_label}"
    average = f"{seven_day_average:.1f}"

    text_body = (
        f"Daily booking update for {date_label}.\n"
        f"Booked yesterday: {booked}\n"
        f"Cancelled: {cancelled}\n"
        f"7-day average: {average}\n"
        f"Scheduled today: {scheduled_today}"
    )
    html_body = (
        f"<p>Daily booking update for {date_label}.</p>"
        "<ul>"
        f"<li>Booked yesterday: {booked}</li>"
        f"<li>Cancelled: {cancelled}</li>"
        f"<li>7-day average: {average}</li>"
        f"<li>Scheduled today: {scheduled_today}</li>"
        "</ul>"
    )

    return DailyUpdateEmail(
        to=owner_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


def to_google_sync_alert_email(
    *,
    owner_email: str,
    stage: GoogleSyncAlertStage,
    reference: str,
    trace_id: str,
) -> AlertEmail:
    """Map a Google sync failure to the owner's alert email (UC-001.AC8, X1).

    ``hour`` reports that the event has not reached the calendar after more than one hour
    of failures; ``final`` reports that the event could not be created and its sync status
    is now ``Failed``. Both name the appointment reference and the trace id.
    """
    if stage == "hour":
        subject = "Google Calendar sync is delayed"
        text_body = (
            f"Google Calendar sync is delayed for appointment {reference}. "
            "The event has not reached your calendar after over an hour of failures. "
            f"Trace id: {trace_id}."
        )
        html_body = (
            f"<p>Google Calendar sync is delayed for appointment {reference}.</p>"
            "<p>The event has not reached your calendar after over an hour of failures.</p>"
            f"<p>Trace id: {trace_id}.</p>"
        )
    elif stage == "final":
        subject = "Google Calendar sync failed"
        text_body = (
            f"Google Calendar sync failed for appointment {reference}. "
            "The event could not be created in your calendar and its sync status is now Failed. "
            f"Trace id: {trace_id}."
        )
        html_body = (
            f"<p>Google Calendar sync failed for appointment {reference}.</p>"
            "<p>The event could not be created in your calendar and its sync status "
            "is now Failed.</p>"
            f"<p>Trace id: {trace_id}.</p>"
        )
    else:
        raise ValueError(f"unknown Google sync alert stage {stage!r}")

    return AlertEmail(
        to=owner_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
    )


def to_google_reconnect_alert_email(
    *,
    owner_email: str,
    trace_id: str,
) -> AlertEmail:
    """Map a revoked Google grant to the owner's reconnect alert email (UC-004.AC2).

    The bodies name the revoked Google Calendar connection and the trace id (X1) so the
    owner can reconnect before the service tries to use the grant again.
    """
    subject = "Reconnect your Google Calendar"
    text_body = (
        "Your Google Calendar connection has been revoked. "
        "Reconnect your Google Calendar to keep creating appointments and updating "
        "your availability. "
        f"Trace id: {trace_id}."
    )
    html_body = (
        "<p>Your Google Calendar connection has been revoked.</p>"
        "<p>Reconnect your Google Calendar to keep creating appointments and updating "
        "your availability.</p>"
        f"<p>Trace id: {trace_id}.</p>"
    )
    return AlertEmail(
        to=owner_email,
        subject=subject,
        text_body=text_body,
        html_body=html_body,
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
