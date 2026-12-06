"""``to_login_error_view`` mapping (S3) — EX-WEB-13/14/15 byte-for-byte.

Covers S-007's mapping interface: ``app.mapping.web_ui.to_login_error_view`` returns
the exact ``kind``/``message`` (and, for a lock, ``reference`` + local ``HH:MM``) from
``specs/architecture/consumers/web-ui.md``. The generic runner
(``tests/test_consumer_examples.py``) also loads these examples; these tests pin the
``timezone`` conversion and the ``reference`` = first 8 chars of the trace id directly.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.mapping.web_ui import (
    to_field_errors_view,
    to_login_error_view,
    to_settings_command,
    to_settings_view,
    to_slot_list_view,
)

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"  # pragma: allowlist secret


@pytest.mark.req("EX-WEB-13")
def test_ex_web_13_invalid():
    assert to_login_error_view("invalid") == {
        "error": {"kind": "invalid", "message": "The email, password or code is not right."}
    }


@pytest.mark.req("EX-WEB-14")
def test_ex_web_14_locked_datetime():
    assert to_login_error_view(
        "locked",
        locked_until=datetime(2026, 12, 1, 13, 35, tzinfo=UTC),
        timezone="Europe/Amsterdam",
        trace_id=TRACE_ID,
    ) == {
        "error": {
            "reference": "4bf92f35",
            "kind": "locked",
            "message": "Too many failed attempts. Try again after 14:35.",
        }
    }


@pytest.mark.req("EX-WEB-14")
def test_ex_web_14_locked_iso_string():
    assert to_login_error_view(
        "locked",
        locked_until="2026-12-01T13:35:00Z",
        timezone="Europe/Amsterdam",
        trace_id=TRACE_ID,
    ) == {
        "error": {
            "reference": "4bf92f35",
            "kind": "locked",
            "message": "Too many failed attempts. Try again after 14:35.",
        }
    }


@pytest.mark.req("EX-WEB-15")
def test_ex_web_15_session_expired():
    assert to_login_error_view("session_expired") == {
        "error": {
            "kind": "sessionExpired",
            "message": ("You were logged out after 8 hours without activity. Please log in again."),
        }
    }


# --------------------------------------------------------------------------- to_slot_list_view


def _slot(start_utc: datetime, end_utc: datetime) -> SimpleNamespace:
    """A duck-typed slot (the mapping must not import ``app.service``)."""
    return SimpleNamespace(start_time=start_utc, end_time=end_utc)


@pytest.mark.req("EX-WEB-1")
def test_ex_web_1_groups_by_local_day_and_renders_local_hhmm():
    # EX-WEB-1's literal output is illustrative: 09:00Z is 10:00 local under Amsterdam in
    # December and 2026-12-01 is a Tuesday. The dedicated test pins the real conversion.
    first = _slot(datetime(2026, 12, 1, 8, 0, tzinfo=UTC), datetime(2026, 12, 1, 8, 30, tzinfo=UTC))
    second = _slot(
        datetime(2026, 12, 1, 8, 30, tzinfo=UTC), datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
    )
    view = to_slot_list_view([first, second], timezone="Europe/Amsterdam")

    assert view == {"days": [{"date": "Tuesday 1 December", "times": ["09:00", "09:30"]}]}
    assert "noSlots" not in view


@pytest.mark.req("EX-WEB-1")
def test_ex_web_1_groups_across_local_days_ascending_and_pins_day_format():
    # Slots given out of order. Amsterdam is UTC+1 in December, so each 08:00/10:00Z start
    # renders one hour later locally; 2 Dec is a Wednesday and 25 Dec a Friday (pins the
    # un-padded day number in "Friday 25 December").
    wednesday = _slot(
        datetime(2026, 12, 2, 8, 0, tzinfo=UTC), datetime(2026, 12, 2, 8, 30, tzinfo=UTC)
    )
    friday = _slot(
        datetime(2026, 12, 25, 10, 0, tzinfo=UTC), datetime(2026, 12, 25, 10, 30, tzinfo=UTC)
    )
    tuesday = _slot(
        datetime(2026, 12, 1, 8, 0, tzinfo=UTC), datetime(2026, 12, 1, 8, 30, tzinfo=UTC)
    )
    view = to_slot_list_view([wednesday, friday, tuesday], timezone="Europe/Amsterdam")

    assert view == {
        "days": [
            {"date": "Tuesday 1 December", "times": ["09:00"]},
            {"date": "Wednesday 2 December", "times": ["09:00"]},
            {"date": "Friday 25 December", "times": ["11:00"]},
        ]
    }
    assert "noSlots" not in view


@pytest.mark.req("EX-WEB-5")
def test_ex_web_5_empty_state_with_phone():
    assert to_slot_list_view([], timezone="Europe/Amsterdam", business_phone="01234 567890") == {
        "days": [],
        "noSlots": {
            "message": "There are no free times in the next 30 days.",
            "businessPhone": "01234 567890",
        },
    }


@pytest.mark.req("UC-001.AC11")
def test_ac11_empty_state_message_and_phone():
    view = to_slot_list_view([], timezone="Europe/Amsterdam", business_phone="01234 567890")
    assert view["days"] == []
    assert view["noSlots"] == {
        "message": "There are no free times in the next 30 days.",
        "businessPhone": "01234 567890",
    }


# ---------------------------------------------------------------- to_settings_view (S-013)

_SETTINGS = {
    "business_timezone": "Europe/Amsterdam",
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street, Amsterdam",
    "owner_notification_email": "owner@example.com",
}

_RECONNECT_BANNER = {
    "kind": "reconnectGoogle",
    "message": "Google Calendar is disconnected, so new bookings can't reach it. Reconnect it.",
}

_SLOT_LENGTH_OPTIONS = [15, 30, 45, 60]


def _settings_block(**overrides) -> dict:
    block = {
        "timeZone": "Europe/Amsterdam",
        "timeZoneLocked": True,
        "slotLengthMinutes": 30,
        "slotLengthOptions": [15, 30, 45, 60],
        "businessPhone": "01234 567890",
        "businessAddress": "1 Main Street, Amsterdam",
        "notificationEmail": "owner@example.com",
    }
    block.update(overrides)
    return block


@pytest.mark.req("EX-WEB-16")
def test_ex_web_16_full_view_byte_for_byte():
    assert to_settings_view(
        settings=_SETTINGS,
        google_connection={"calendar_id": "primary", "connection_status": "revoked"},
        flagged_count=2,
    ) == {
        "banner": _RECONNECT_BANNER,
        "google": {"status": "Disconnected", "calendar": "primary", "action": "Reconnect"},
        "settings": _settings_block(),
        "flaggedCount": 2,
    }


@pytest.mark.req("EX-WEB-16")
def test_ex_web_16_connected_has_no_banner():
    view = to_settings_view(
        settings=_SETTINGS,
        google_connection={"calendar_id": "primary", "connection_status": "connected"},
        flagged_count=0,
    )

    assert view["banner"] is None
    assert view["google"] == {
        "status": "Connected",
        "calendar": "primary",
        "action": "Reconnect",
    }
    assert view["settings"]["timeZoneLocked"] is True


@pytest.mark.req("EX-WEB-16")
def test_ex_web_16_no_connection_row_is_a_connect_state():
    view = to_settings_view(settings=None, google_connection=None, flagged_count=0)

    assert view["banner"] is None
    assert view["google"]["action"] == "Connect"
    assert view["google"]["status"] == "Not connected"


@pytest.mark.req("EX-WEB-16")
def test_ex_web_16_no_settings_row_renders_defaults():
    view = to_settings_view(
        settings=None,
        google_connection={"calendar_id": "primary", "connection_status": "connected"},
        flagged_count=0,
    )

    assert view["settings"] == {
        "timeZone": "",
        "timeZoneLocked": False,
        "slotLengthMinutes": 30,
        "slotLengthOptions": [15, 30, 45, 60],
        "businessPhone": "",
        "businessAddress": "",
        "notificationEmail": "",
    }


# ---------------------------------------------------------------- to_settings_command (S-013)


@pytest.mark.req("EX-WEB-17")
def test_ex_web_17_command_byte_for_byte():
    assert to_settings_command(
        timeZone="Europe/Amsterdam",
        slotLengthMinutes=45,
        businessPhone="01234 567890",
        businessAddress="1 Main Street, Amsterdam",
        notificationEmail="owner@example.com",
    ) == {
        "settings": {
            "business_timezone": "Europe/Amsterdam",
            "slot_length_minutes": 45,
            "business_phone": "01234 567890",
            "business_address": "1 Main Street, Amsterdam",
            "owner_notification_email": "owner@example.com",
        }
    }


# ---------------------------------------------------------------- to_field_errors_view (S-013)


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_field_errors_byte_for_byte():
    assert to_field_errors_view(
        errors=[
            {"field": "customer_name", "code": "length"},
            {"field": "customer_email", "code": "invalid_email"},
            {"field": "note", "code": "too_long"},
        ]
    ) == {
        "fieldErrors": {
            "name": "Enter a name of 2 to 100 characters.",
            "email": "Enter a valid email address, like name@example.com.",
            "note": "Keep the note to 500 characters or fewer.",
        }
    }


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_slot_length_message():
    assert to_field_errors_view(errors=[{"field": "slot_length_minutes", "code": "invalid"}]) == {
        "fieldErrors": {
            "slotLengthMinutes": "Choose an appointment length of 15, 30, 45 or 60 minutes."
        }
    }


@pytest.mark.req("EX-WEB-6")
def test_ex_web_6_timezone_message():
    assert to_field_errors_view(errors=[{"field": "business_timezone", "code": "invalid"}]) == {
        "fieldErrors": {"timeZone": "Choose a valid time zone."}
    }
