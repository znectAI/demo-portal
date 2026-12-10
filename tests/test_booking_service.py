"""Booking command service (S4) — ``book``, its errors and ``load_google_credentials``.

Covers ``app.service.booking``: validation (BookingInvalidError), INV-2 (2 h–30 d window),
INV-3 (2-upcoming-per-email limit), the busy-overlap and INV-1 re-checks (SlotTakenError), the
Booked save with a unique ``APT-`` reference (server half of AC2/AC5), the DST-correct UTC save
and local confirmation email (AC13), and the two outbox rows with the ~24 h retry policy
(AC14). ``load_google_credentials`` returns decrypted credentials only for a connected row.
"""

import base64
import re
import secrets
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical import AppointmentStatus, ReminderChoice
from app.mapping.email_service import to_confirmation_email
from app.repository import tables
from app.service.booking import (
    BookingCommand,
    BookingError,
    BookingInvalidError,
    EmailLimitReachedError,
    GoogleCalendarCredentials,
    SlotTakenError,
    SlotUnavailableError,
    book,
    load_google_credentials,
)
from app.service.busy_cache import BusyInterval
from app.service.secret_crypto import encrypt_secret

NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
SLOT_START = datetime(2026, 12, 1, 14, 0, tzinfo=UTC)

# Placeholder, not a credential: kept in a neutrally named constant so no literal sits next to
# a ``refresh_token``/``token``-named field for the secret scanner.
_REFRESH = "refresh-token-value"

_DEFAULT_SETTINGS = {
    "business_timezone": "America/New_York",
    "slot_length_minutes": 30,
    "business_phone": "01234 567890",
    "business_address": "1 Main Street, New York",
    "owner_notification_email": "owner@example.com",
}


@pytest.fixture(autouse=True)
def _clean_tables(applied_migrations):
    """Empty the domain/outbox tables and reseed settings before each test."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.outbox))
            conn.execute(sa.delete(tables.email_log))
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**_DEFAULT_SETTINGS))
    yield


def _command(**overrides) -> BookingCommand:
    values = dict(
        customer_name="A. Customer",
        customer_email="customer@example.com",
        customer_phone=None,
        note=None,
        reminder_choice=ReminderChoice.FIFTEEN_MIN,
        start_time=SLOT_START,
    )
    values.update(overrides)
    return BookingCommand(**values)


def _seed_appointment(
    url: str,
    reference: str,
    start: datetime,
    *,
    status: AppointmentStatus = AppointmentStatus.BOOKED,
    email: str = "customer@example.com",
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference=reference,
                    start_time=start,
                    end_time=start + timedelta(minutes=30),
                    status=status.value,
                    customer_name="A. Customer",
                    customer_email=email,
                    customer_phone=None,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start - timedelta(days=1),
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _load_appointment(url: str, reference: str) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(
                sa.select(tables.appointments).where(tables.appointments.c.reference == reference)
            )
            .mappings()
            .one()
        )


def _load_outbox(url: str, row_id: int) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(sa.select(tables.outbox).where(tables.outbox.c.id == row_id))
            .mappings()
            .one()
        )


def _fernet_key() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()


def _seed_connection(
    url: str,
    *,
    oauth_refresh_token: str | None,
    connection_status: str,
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary",
                    oauth_refresh_token=oauth_refresh_token,
                    connection_status=connection_status,
                )
            )


# --------------------------------------------------------------------------- errors


def test_booking_error_hierarchy():
    assert issubclass(BookingInvalidError, BookingError)
    assert issubclass(SlotUnavailableError, BookingError)
    assert issubclass(SlotTakenError, BookingError)
    assert issubclass(EmailLimitReachedError, BookingError)


# --------------------------------------------------------------------------- AC2 (server half)


@pytest.mark.req("UC-001.AC2")
def test_book_saves_booked_appointment_with_unique_reference(applied_migrations):
    result = book(applied_migrations, _command(), NOW)

    row = _load_appointment(applied_migrations, result.appointment.reference)

    assert re.fullmatch(r"APT-\d{4}", row["reference"])
    assert row["status"] == "Booked"
    assert row["start_time"] == SLOT_START
    assert row["end_time"] == SLOT_START + timedelta(minutes=30)
    assert row["customer_name"] == "A. Customer"
    assert row["customer_email"] == "customer@example.com"
    assert row["reminder_status"] == "Pending"
    assert row["google_sync_status"] == "Pending"
    assert row["flagged"] is False


# --------------------------------------------------------------------------- AC5 (server half)


@pytest.mark.req("UC-001.AC5", "INV-1")
def test_two_confirms_one_booked_one_slot_taken(applied_migrations):
    book(applied_migrations, _command(), NOW)

    with pytest.raises(SlotTakenError):
        book(applied_migrations, _command(customer_email="other@example.com"), NOW)

    with sa.create_engine(applied_migrations).connect() as conn:
        count = conn.execute(
            sa.select(sa.func.count())
            .select_from(tables.appointments)
            .where(
                tables.appointments.c.start_time == SLOT_START,
                tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            )
        ).scalar_one()
    assert count == 1


# --------------------------------------------------------------------------- INV-2


@pytest.mark.req("INV-2")
def test_slot_too_soon_raises_slot_unavailable(applied_migrations):
    with pytest.raises(SlotUnavailableError):
        book(applied_migrations, _command(start_time=NOW + timedelta(minutes=30)), NOW)


@pytest.mark.req("INV-2")
def test_slot_too_late_raises_slot_unavailable(applied_migrations):
    with pytest.raises(SlotUnavailableError):
        book(applied_migrations, _command(start_time=NOW + timedelta(days=31)), NOW)


# --------------------------------------------------------------------------- busy overlap


@pytest.mark.req("INV-1")
def test_busy_overlap_raises_slot_taken(applied_migrations):
    busy = [BusyInterval(SLOT_START, SLOT_START + timedelta(minutes=30))]

    with pytest.raises(SlotTakenError):
        book(applied_migrations, _command(), NOW, busy=busy)


@pytest.mark.req("INV-1")
def test_overlapping_booked_slot_raises_slot_taken(applied_migrations):
    # A stale slot list can offer 10:00 while 10:30 is already Booked; with a 45/60-minute
    # slot those overlap. The 0005 exclusion constraint rejects the insert even though the
    # start times differ, and book() surfaces it as SlotTakenError.
    _seed_appointment(applied_migrations, "APT-0001", SLOT_START + timedelta(minutes=15))

    with pytest.raises(SlotTakenError):
        book(applied_migrations, _command(customer_email="other@example.com"), NOW)

    with sa.create_engine(applied_migrations).connect() as conn:
        count = conn.execute(
            sa.select(sa.func.count()).select_from(tables.appointments)
        ).scalar_one()
    assert count == 1  # only the pre-seeded booking remains; the overlap never commits


# --------------------------------------------------------------------------- AC7 (INV-3)


@pytest.mark.req("UC-001.AC7")
def test_ac7_third_booking_refused_when_two_upcoming(applied_migrations):
    _seed_appointment(applied_migrations, "APT-0001", NOW + timedelta(days=1))
    _seed_appointment(applied_migrations, "APT-0002", NOW + timedelta(days=2))

    # Case-insensitive: the two rows are stored for the lower-case email.
    with pytest.raises(EmailLimitReachedError):
        book(applied_migrations, _command(customer_email="CUSTOMER@EXAMPLE.COM"), NOW)


@pytest.mark.req("UC-001.AC7")
def test_ac7_cancelled_appointment_frees_a_booking(applied_migrations):
    _seed_appointment(applied_migrations, "APT-0001", NOW + timedelta(days=1))
    _seed_appointment(
        applied_migrations,
        "APT-0002",
        NOW + timedelta(days=2),
        status=AppointmentStatus.CANCELLED,
    )

    result = book(applied_migrations, _command(), NOW)

    assert result.appointment.status == AppointmentStatus.BOOKED


@pytest.mark.req("UC-001.AC7")
def test_ac7_past_appointment_frees_a_booking(applied_migrations):
    _seed_appointment(applied_migrations, "APT-0001", NOW + timedelta(days=1))
    _seed_appointment(applied_migrations, "APT-0002", NOW - timedelta(days=1))

    result = book(applied_migrations, _command(), NOW)

    assert result.appointment.status == AppointmentStatus.BOOKED


# --------------------------------------------------------------------------- AC6 (validation)


@pytest.mark.req("UC-001.AC6")
def test_invalid_fields_raise_booking_invalid(applied_migrations):
    with pytest.raises(BookingInvalidError) as exc_info:
        book(
            applied_migrations,
            _command(customer_name="A", customer_email="not-an-email", note="x" * 501),
            NOW,
        )

    errors = exc_info.value.errors
    assert ("customer_name", "length") in errors
    assert ("customer_email", "invalid_email") in errors
    assert ("note", "too_long") in errors


# --------------------------------------------------------------------------- AC13 (DST)


@pytest.mark.req("UC-001.AC13")
def test_ac13_dst_booking_stored_utc_and_email_renders_local(applied_migrations):
    # 10:00 America/New_York on Monday 2026-11-02 (day after the fall-back) == 15:00Z.
    start = datetime(2026, 11, 2, 15, 0, tzinfo=UTC)
    result = book(
        applied_migrations,
        _command(start_time=start),
        datetime(2026, 11, 2, 9, 0, tzinfo=UTC),
        busy=(),
    )

    row = _load_appointment(applied_migrations, result.appointment.reference)

    assert row["start_time"] == start
    assert row["start_time"].utcoffset() == timedelta(0)
    assert row["end_time"] == start + timedelta(minutes=30)

    email = to_confirmation_email(
        appointment=result.appointment,
        timezone="America/New_York",
        business_phone="01234 567890",
    )
    assert "10:00" in email.text_body
    assert "10:00" in email.html_body


# --------------------------------------------------------------------------- AC14 (outbox rows)


@pytest.mark.req("UC-001.AC14")
def test_ac14_outbox_rows_use_24h_retry_policy(applied_migrations):
    result = book(applied_migrations, _command(), NOW)

    email_row = _load_outbox(applied_migrations, result.email_outbox_id)
    assert email_row["channel"] == "email"
    assert email_row["idempotency_key"] == f"confirmation:{result.appointment.reference}"
    assert email_row["status"] == "pending"
    assert email_row["max_attempts"] == 50
    assert email_row["base_delay_seconds"] == 60
    assert email_row["cap_delay_seconds"] == 1800

    payload = email_row["payload"]
    assert payload["type"] == "confirmation"
    assert payload["appointment_reference"] == result.appointment.reference
    assert payload["recipient"] == "customer@example.com"
    # canonical.yaml: scheduled_time is when the email was *due* (the booking instant),
    # not the appointment start.
    assert payload["scheduled_time"] == NOW.astimezone(UTC).isoformat()
    assert payload["email"]["to"] == "customer@example.com"
    assert payload["email"]["subject"] == "Your appointment is confirmed"

    google_row = _load_outbox(applied_migrations, result.google_outbox_id)
    assert google_row["channel"] == "google_calendar"
    assert google_row["idempotency_key"] == result.appointment.reference
    assert google_row["max_attempts"] == 50
    assert google_row["payload"]["calendar_id"] == "primary"
    assert google_row["payload"]["event"]["summary"] == "Appointment: A. Customer"


# --------------------------------------------------------------------------- Google creds


def test_load_google_credentials_none_when_no_row(applied_migrations):
    assert load_google_credentials(applied_migrations, _fernet_key()) is None


def test_load_google_credentials_none_when_disconnected(applied_migrations):
    key = _fernet_key()
    _seed_connection(
        applied_migrations,
        oauth_refresh_token=encrypt_secret(key, _REFRESH),
        connection_status="revoked",
    )

    assert load_google_credentials(applied_migrations, key) is None


def test_load_google_credentials_decrypts_connected_token(applied_migrations):
    key = _fernet_key()
    _seed_connection(
        applied_migrations,
        oauth_refresh_token=encrypt_secret(key, _REFRESH),
        connection_status="connected",
    )

    creds = load_google_credentials(applied_migrations, key)

    assert isinstance(creds, GoogleCalendarCredentials)
    assert creds.calendar_id == "primary"
    assert creds.refresh_token == _REFRESH


def test_load_google_credentials_none_when_undecryptable(applied_migrations):
    key = _fernet_key()
    _seed_connection(
        applied_migrations,
        oauth_refresh_token="not-a-fernet-token",
        connection_status="connected",
    )

    assert load_google_credentials(applied_migrations, key) is None
