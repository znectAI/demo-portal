"""Reminder email mapping (S1, issue-55).

Covers ``app.mapping.email_service.to_reminder_email`` and its ``ReminderEmail``
result: the customer's address, a subject, and plain + HTML English bodies that
render the start in the business time zone (the ``%A %-d %B at %H:%M`` shape shared
with the confirmation) and name the business address, the business phone and the
appointment reference (UC-002.AC1).
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.canonical import (
    Appointment,
    AppointmentStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.mapping.email_service import ReminderEmail, to_reminder_email


def _appointment(start_time: datetime) -> Appointment:
    """A deterministic Booked appointment with the default 15-minute reminder."""
    return Appointment(
        reference="APT-0017",
        start_time=start_time,
        end_time=start_time + timedelta(minutes=30),
        status=AppointmentStatus.BOOKED,
        customer_name="A. Customer",
        customer_email="customer@example.com",
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=datetime(2026, 11, 30, tzinfo=UTC),
        google_sync_status=GoogleSyncStatus.PENDING,
        flagged=False,
    )


@pytest.mark.req("UC-002.AC1")
def test_reminder_email_shows_date_time_address_phone():
    # 2026-12-01 14:00 UTC is Tuesday 1 December 09:00 in America/New_York (EST).
    email = to_reminder_email(
        appointment=_appointment(datetime(2026, 12, 1, 14, 0, tzinfo=UTC)),
        timezone="America/New_York",
        business_phone="01234 567890",
        business_address="1 Main Street, New York",
    )

    assert isinstance(email, ReminderEmail)
    assert email.to == "customer@example.com"
    assert email.subject

    # Both bodies render the local start (not the UTC instant) and carry the address,
    # the phone and the reference the reminder must show.
    for body in (email.text_body, email.html_body):
        assert "Tuesday 1 December" in body
        assert "09:00" in body
        assert "1 Main Street, New York" in body
        assert "01234 567890" in body
        assert "APT-0017" in body
    assert "14:00" not in email.text_body  # the UTC clock never appears
