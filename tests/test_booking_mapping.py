"""Booking view-model mappings (S2) — EX-WEB-2/3/8/9 byte-for-byte.

Pins ``app.mapping.web_ui``'s three new mapping functions against their consumer examples:

- ``to_booking_command`` (EX-WEB-3): the form fields become the canonical
  ``appointment_command``, with ``end_time`` = ``slot`` + ``slot_length_minutes`` (30-minute
  default);
- ``to_booking_confirmation_view`` (EX-WEB-2): reference, local ``dateTime`` and the
  "call to cancel" note;
- ``to_booking_error_view`` (EX-WEB-8/9): the slot-taken / email-limit error bodies, with
  ``reference`` = the first 8 characters of the trace id.

Each mapping is pure and takes duck-typed inputs (the mappings must not import the service
layer), so the tests pass ``SimpleNamespace``/plain strings.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.mapping.web_ui import (
    to_booking_command,
    to_booking_confirmation_view,
    to_booking_error_view,
)

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret


@pytest.mark.req("EX-WEB-3")
def test_ex_web_3_command_byte_for_byte():
    assert to_booking_command(
        name="A. Customer",
        email="customer@example.com",
        phone="01234 567890",
        note="",
        reminder="15_min",
        slot="2026-12-01T14:00:00Z",
    ) == {
        "appointment_command": {
            "customer_name": "A. Customer",
            "customer_email": "customer@example.com",
            "customer_phone": "01234 567890",
            "note": "",
            "reminder_choice": "15_min",
            "start_time": "2026-12-01T14:00:00Z",
            "end_time": "2026-12-01T14:30:00Z",
        }
    }


@pytest.mark.req("EX-WEB-3")
def test_ex_web_3_end_time_uses_slot_length_minutes():
    command = to_booking_command(
        name="A. Customer",
        email="customer@example.com",
        phone=None,
        note=None,
        reminder="none",
        slot="2026-12-01T14:00:00Z",
        slot_length_minutes=45,
    )

    assert command["appointment_command"]["end_time"] == "2026-12-01T14:45:00Z"
    assert command["appointment_command"]["reminder_choice"] == "none"


@pytest.mark.req("EX-WEB-3")
def test_ex_web_3_end_time_defaults_to_thirty_minutes():
    # EX-WEB-3 does not pass ``slot_length_minutes``; the mapping supplies the 30-minute default.
    command = to_booking_command(
        name="A. Customer",
        email="customer@example.com",
        phone=None,
        note=None,
        reminder="15_min",
        slot="2026-12-01T14:00:00Z",
    )

    assert command["appointment_command"]["end_time"] == "2026-12-01T14:30:00Z"


@pytest.mark.req("EX-WEB-2")
def test_ex_web_2_confirmation_byte_for_byte():
    appointment = SimpleNamespace(
        reference="APT-0001",
        start_time=datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
        reminder_choice="15_min",
    )

    assert to_booking_confirmation_view(
        appointment=appointment,
        timezone="America/New_York",
        business_phone="01234 567890",
    ) == {
        "confirmation": {
            "reference": "APT-0001",
            "dateTime": "Tuesday 1 December, 09:00",
            "cancelNote": "To cancel or change, please call 01234 567890",
        }
    }


@pytest.mark.req("EX-WEB-8")
def test_ex_web_8_slot_taken_error_byte_for_byte():
    assert to_booking_error_view(
        error="slot_taken",
        business_phone="01234 567890",
        trace_id=TRACE_ID,
    ) == {
        "error": {
            "reference": "4bf92f35",
            "kind": "slotTaken",
            "message": "This time was just booked, please pick another.",
            "returnTo": "slots",
            "keepDetails": True,
        }
    }


@pytest.mark.req("EX-WEB-9")
def test_ex_web_9_limit_reached_error_byte_for_byte():
    assert to_booking_error_view(
        error="email_limit_reached",
        business_phone="01234 567890",
        trace_id=TRACE_ID,
    ) == {
        "error": {
            "reference": "4bf92f35",
            "kind": "limitReached",
            "message": (
                "You already have 2 upcoming appointments. "
                "Please call 01234 567890 to book another."
            ),
            "returnTo": None,
            "keepDetails": True,
        }
    }


@pytest.mark.req("EX-WEB-8")
def test_booking_error_reference_is_first_eight_trace_chars():
    view = to_booking_error_view(
        error="slot_taken",
        business_phone="01234 567890",
        trace_id=TRACE_ID,
    )

    assert view["error"]["reference"] == TRACE_ID[:8]
