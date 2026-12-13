"""Confirmation mapping EX-EMAIL-1 and the delivery-event mapping (S1).

AC1 (EX-EMAIL-1): ``to_confirmation_email`` returns the documented ``to``/``subject``/
``text_body``/``html_body``/``attachment`` with the start time rendered in the business
timezone.

AC2 (R-INT-10): the ``.ics`` attachment is ``text/calendar``; its VEVENT carries the
reference and UTC start/end (DST-correct).

Also this step's own interfaces: the ``Attachment``/``ConfirmationEmail`` dataclasses,
``EmailDeliveryStatus``/``EmailDeliveryEvent``, and ``email_event_from_json`` (a valid body
is accepted; a missing ``trace_id`` or an unknown ``type`` raises ``ValueError`` → api 422).
"""

from dataclasses import fields
from datetime import UTC, datetime, timedelta

import pytest

from app.canonical import (
    Appointment,
    AppointmentStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.mapping import email_service as mapping

# The EX-EMAIL-1 demo slot "Monday 1 December, 09:00" in Europe/Amsterdam (also the slot
# the screens show). Amsterdam is CET (UTC+1) in December, so 09:00 local is 08:00 UTC:
# the body renders "Monday 1 December at 09:00" while the .ics keeps the UTC instant.
START = datetime(2025, 12, 1, 8, 0, tzinfo=UTC)
END = datetime(2025, 12, 1, 8, 30, tzinfo=UTC)
REFERENCE = "APT-0001"
TIMEZONE = "Europe/Amsterdam"
BUSINESS_PHONE = "01234 567890"

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret


def _appointment(**overrides) -> Appointment:
    """A complete canonical appointment; the mapping reads its email/start/end/reference."""
    values = dict(
        reference=REFERENCE,
        start_time=START,
        end_time=END,
        status=AppointmentStatus.BOOKED,
        customer_name="Customer",
        customer_email="customer@example.com",
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=START - timedelta(days=1),
        google_sync_status=GoogleSyncStatus.PENDING,
        flagged=False,
    )
    values.update(overrides)
    return Appointment(**values)


@pytest.mark.req("EX-EMAIL-1")
def test_ac1_confirmation_email_matches_ex_email_1():
    email = mapping.to_confirmation_email(
        appointment=_appointment(),
        timezone=TIMEZONE,
        business_phone=BUSINESS_PHONE,
    )

    assert email.to == "customer@example.com"
    assert email.subject == "Your appointment is confirmed"
    assert email.text_body == (
        "Your appointment is on Monday 1 December at 09:00. Reference APT-0001."
    )
    assert email.html_body == (
        "<p>Your appointment is on Monday 1 December at <b>09:00</b>. Reference APT-0001.</p>"
    )
    assert email.attachment is not None
    assert email.attachment.name == "appointment.ics"
    assert email.attachment.content_type == "text/calendar"
    assert email.attachment.content.startswith("BEGIN:VCALENDAR")


@pytest.mark.req("EX-EMAIL-1")
def test_ac1_start_time_rendered_in_business_timezone():
    # 08:00 UTC is 09:00 in Amsterdam (CET, winter): the body must show the local time, the
    # HTML wraps the time in <b>, and the raw UTC time must not leak into the body.
    email = mapping.to_confirmation_email(
        appointment=_appointment(),
        timezone=TIMEZONE,
        business_phone=BUSINESS_PHONE,
    )
    assert " at 09:00." in email.text_body
    assert "<b>09:00</b>" in email.html_body
    assert "08:00" not in email.text_body
    assert "08:00" not in email.html_body


@pytest.mark.req("EX-EMAIL-1")
def test_ac2_ics_attachment_content_and_utc_times():
    email = mapping.to_confirmation_email(
        appointment=_appointment(),
        timezone=TIMEZONE,
        business_phone=BUSINESS_PHONE,
    )
    attachment = email.attachment

    assert attachment.name == "appointment.ics"
    assert attachment.content_type == "text/calendar"

    content = attachment.content
    assert "BEGIN:VCALENDAR" in content
    assert "BEGIN:VEVENT" in content
    assert "END:VEVENT" in content
    assert "UID:APT-0001" in content
    # The .ics carries the UTC instant, never the business-local rendering.
    assert "DTSTART:20251201T080000Z" in content
    assert "DTEND:20251201T083000Z" in content
    assert "SUMMARY:Appointment" in content
    # DESCRIPTION carries the reference and the change/cancel phone line.
    assert "APT-0001" in content
    assert "To change or cancel, call 01234 567890." in content


@pytest.mark.req("EX-EMAIL-1")
def test_ac2_ics_utc_times_are_dst_correct():
    # A summer instant (EDT, UTC-4) renders 05:00 in New York but the .ics stays UTC, so the
    # calendar file is DST-correct in any client regardless of the business timezone.
    summer = datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
    appointment = _appointment(
        start_time=summer,
        end_time=summer + timedelta(minutes=30),
    )
    email = mapping.to_confirmation_email(
        appointment=appointment,
        timezone="America/New_York",
        business_phone=BUSINESS_PHONE,
    )

    assert "DTSTART:20260601T090000Z" in email.attachment.content
    assert "DTEND:20260601T093000Z" in email.attachment.content
    # The body, in contrast, shows the business-local (EDT) time.
    assert "at 05:00." in email.text_body


def test_attachment_dataclass_fields():
    assert {field.name for field in fields(mapping.Attachment)} == {
        "name",
        "content_type",
        "content",
    }


def test_confirmation_email_dataclass_fields():
    assert {field.name for field in fields(mapping.ConfirmationEmail)} == {
        "to",
        "subject",
        "text_body",
        "html_body",
        "attachment",
    }


def test_email_delivery_status_values():
    assert mapping.EmailDeliveryStatus.DELIVERED.value == "delivered"
    assert mapping.EmailDeliveryStatus.BOUNCED.value == "bounced"


def test_email_delivery_event_fields():
    assert {field.name for field in fields(mapping.EmailDeliveryEvent)} == {
        "trace_id",
        "status",
        "recipient",
        "occurred_at",
    }


def test_email_event_from_json_valid_body():
    event = mapping.email_event_from_json(
        {
            "trace_id": TRACE_ID,
            "type": "delivered",
            "recipient": "jane@example.com",
            "occurred_at": "2026-12-01T10:00:00+00:00",
        }
    )

    assert event.trace_id == TRACE_ID
    assert event.status == mapping.EmailDeliveryStatus.DELIVERED
    assert event.recipient == "jane@example.com"
    assert event.occurred_at == datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def test_email_event_from_json_optional_fields_default_none():
    event = mapping.email_event_from_json({"trace_id": TRACE_ID, "type": "bounced"})

    assert event.status == mapping.EmailDeliveryStatus.BOUNCED
    assert event.recipient is None
    assert event.occurred_at is None


def test_email_event_from_json_missing_trace_id_raises():
    with pytest.raises(ValueError):
        mapping.email_event_from_json({"type": "delivered"})


def test_email_event_from_json_unknown_type_raises():
    with pytest.raises(ValueError):
        mapping.email_event_from_json({"trace_id": TRACE_ID, "type": "opened"})


def test_email_event_from_json_missing_type_raises():
    with pytest.raises(ValueError):
        mapping.email_event_from_json({"trace_id": TRACE_ID})


# ---------------------------------------------------------------- Google sync alerts (S3)


def test_alert_email_dataclass_fields():
    assert {field.name for field in fields(mapping.AlertEmail)} == {
        "to",
        "subject",
        "text_body",
        "html_body",
    }


def test_google_sync_alert_email_hour():
    email = mapping.to_google_sync_alert_email(
        owner_email="owner@example.com",
        stage="hour",
        reference=REFERENCE,
        trace_id=TRACE_ID,
    )

    assert email.to == "owner@example.com"
    assert email.subject == "Google Calendar sync is delayed"
    # X1: the alert names the reference and trace id, and says the event has not
    # reached the calendar after over an hour of failures.
    assert REFERENCE in email.text_body
    assert TRACE_ID in email.text_body
    assert "over an hour" in email.text_body.lower()
    assert REFERENCE in email.html_body
    assert TRACE_ID in email.html_body


def test_google_sync_alert_email_final():
    email = mapping.to_google_sync_alert_email(
        owner_email="owner@example.com",
        stage="final",
        reference=REFERENCE,
        trace_id=TRACE_ID,
    )

    assert email.to == "owner@example.com"
    assert email.subject == "Google Calendar sync failed"
    # X1 + UC-001.AC8: the event could not be created and its sync status is now Failed,
    # naming the reference and trace id.
    assert REFERENCE in email.text_body
    assert TRACE_ID in email.text_body
    assert "could not" in email.text_body.lower()
    assert "Failed" in email.text_body
    assert REFERENCE in email.html_body
    assert TRACE_ID in email.html_body


# ---------------------------------------------------------------- reconnect alert (S-025 S2)


@pytest.mark.req("UC-004.AC2")
def test_google_reconnect_alert_email_mapping():
    email = mapping.to_google_reconnect_alert_email(
        owner_email="owner@example.com",
        trace_id=TRACE_ID,
    )

    assert isinstance(email, mapping.AlertEmail)
    assert email.to == "owner@example.com"
    assert email.subject == "Reconnect your Google Calendar"
    # The bodies name the revoked connection and the trace id (X1).
    assert "Google Calendar" in email.text_body
    assert "Google Calendar" in email.html_body
    assert TRACE_ID in email.text_body
    assert TRACE_ID in email.html_body
