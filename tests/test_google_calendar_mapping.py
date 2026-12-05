"""Google Calendar event mapping EX-GCAL-1 (S1).

AC1 (EX-GCAL-1): ``to_google_event`` returns the documented event body — the title
``Appointment: <customer name>``, ``start``/``end`` ``dateTime`` in UTC
``%Y-%m-%dT%H:%M:%SZ``, the newline-joined description, and the ``portalRef`` private
extended property — and matches the spec example byte-for-byte.

AC2 (R-RULE-6, implemented by EX-GCAL-1's description contract): the ``Reminder:`` line
renders "15 minutes before" / "1 hour before" / "24 hours before" / "No reminder" for each
``reminder_choice``, and an empty phone or note omits its line.
"""

from datetime import UTC, datetime

import pytest
from app.mapping.google_calendar import to_google_event

from app.canonical import (
    Appointment,
    AppointmentStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)

REFERENCE = "APT-0001"
START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
END = datetime(2026, 12, 1, 9, 30, tzinfo=UTC)

# The EX-GCAL-1 output exactly as the spec pins it (phone present, note empty).
SPEC_EVENT = {
    "summary": "Appointment: A. Customer",
    "start": {"dateTime": "2026-12-01T09:00:00Z"},
    "end": {"dateTime": "2026-12-01T09:30:00Z"},
    "description": (
        "Reference: APT-0001\n"
        "Email: customer@example.com\n"
        "Phone: 01234 567890\n"
        "Reminder: 15 minutes before"
    ),
    "extendedProperties": {"private": {"portalRef": "APT-0001"}},
}


def _appointment(**overrides) -> Appointment:
    """A canonical appointment matching the EX-GCAL-1 input (phone set, note empty)."""
    values = dict(
        reference=REFERENCE,
        start_time=START,
        end_time=END,
        status=AppointmentStatus.BOOKED,
        customer_name="A. Customer",
        customer_email="customer@example.com",
        customer_phone="01234 567890",
        note="",
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        reminder_status=ReminderStatus.PENDING,
        created_at=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
        google_sync_status=GoogleSyncStatus.PENDING,
        flagged=False,
    )
    values.update(overrides)
    return Appointment(**values)


@pytest.mark.req("EX-GCAL-1")
def test_ac1_ex_gcal_1_matches_spec_example():
    assert to_google_event(_appointment()) == SPEC_EVENT


@pytest.mark.req("EX-GCAL-1")
def test_ac1_event_shape_and_utc_datetime_format():
    event = to_google_event(_appointment())

    assert set(event) == {"summary", "start", "end", "description", "extendedProperties"}
    # start/end render the UTC instant exactly (``%Y-%m-%dT%H:%M:%SZ``, trailing ``Z``).
    assert event["start"] == {"dateTime": "2026-12-01T09:00:00Z"}
    assert event["end"] == {"dateTime": "2026-12-01T09:30:00Z"}
    assert event["extendedProperties"] == {"private": {"portalRef": "APT-0001"}}


@pytest.mark.req("EX-GCAL-1")
def test_ac1_summary_and_portalref_use_customer_and_reference():
    event = to_google_event(_appointment(customer_name="B. Shopper", reference="APT-0042"))

    assert event["summary"] == "Appointment: B. Shopper"
    assert event["extendedProperties"]["private"]["portalRef"] == "APT-0042"


@pytest.mark.req("EX-GCAL-1")
@pytest.mark.parametrize(
    ("choice", "wording"),
    [
        (ReminderChoice.FIFTEEN_MIN, "15 minutes before"),
        (ReminderChoice.ONE_HOUR, "1 hour before"),
        (ReminderChoice.TWENTY_FOUR_HOURS, "24 hours before"),
        (ReminderChoice.NONE, "No reminder"),
    ],
)
def test_ac2_description_reminder_wordings(choice, wording):
    event = to_google_event(_appointment(reminder_choice=choice))

    # The Reminder line is always last.
    assert event["description"].splitlines()[-1] == f"Reminder: {wording}"


@pytest.mark.req("EX-GCAL-1")
@pytest.mark.parametrize(("phone", "note"), [(None, None), ("", "")])
def test_ac2_description_omits_empty_phone_and_note(phone, note):
    event = to_google_event(_appointment(customer_phone=phone, note=note))

    assert event["description"] == (
        "Reference: APT-0001\nEmail: customer@example.com\nReminder: 15 minutes before"
    )
    assert "Phone:" not in event["description"]
    assert "Note:" not in event["description"]


@pytest.mark.req("EX-GCAL-1")
def test_ac2_description_line_order():
    event = to_google_event(_appointment(customer_phone="01234 567890", note="Near the station"))

    assert event["description"].splitlines() == [
        "Reference: APT-0001",
        "Email: customer@example.com",
        "Phone: 01234 567890",
        "Note: Near the station",
        "Reminder: 15 minutes before",
    ]
