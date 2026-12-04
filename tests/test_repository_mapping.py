"""Row-to-canonical mappers (S3).

Covers P-ADR-006 (the repository exposes one row→canonical mapper per entity, converting
stored ``text`` to the canonical enum and deriving ``Appointment.reminder_due_time``) and
X1 (``trace_id`` maps through as ``str | None`` on ``email_log`` and ``audit_log``).

Each mapper takes a ``Mapping[str, Any]`` (an SQLAlchemy Core ``Row`` or a dict), so the
tests pass plain dicts.
"""

from datetime import UTC, datetime, timedelta

import pytest

from app.canonical import (
    Appointment,
    AppointmentStatus,
    AuditEventType,
    AuditLog,
    EmailLog,
    EmailLogStatus,
    EmailLogType,
    GoogleConnection,
    GoogleConnectionStatus,
    GoogleSyncStatus,
    OwnerAccount,
    ReminderChoice,
    ReminderStatus,
    Settings,
)
from app.repository import mappers

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"


def _start_time() -> datetime:
    return datetime(2026, 1, 15, 9, 0, tzinfo=UTC)


def _appointment_row(**overrides) -> dict:
    start = _start_time()
    row = {
        "reference": "APPT-0001",
        "start_time": start,
        "end_time": start + timedelta(minutes=30),
        "status": "Booked",
        "customer_name": "Jane Doe",
        "customer_email": "jane@example.com",
        "customer_phone": "07123 456789",
        "note": "prefers a ground-floor room",
        "reminder_choice": "15_min",
        "reminder_status": "Pending",
        "created_at": start - timedelta(days=1),
        "google_event_id": "evt-123",
        "google_sync_status": "Synced",
        "flagged": False,
    }
    row.update(overrides)
    return row


@pytest.mark.req("P-ADR-006")
def test_appointment_from_row():
    start = _start_time()
    model = mappers.appointment_from_row(_appointment_row())

    assert isinstance(model, Appointment)
    assert model.reference == "APPT-0001"
    assert model.start_time == start
    assert model.end_time == start + timedelta(minutes=30)
    assert model.customer_name == "Jane Doe"
    assert model.customer_email == "jane@example.com"
    assert model.customer_phone == "07123 456789"
    assert model.note == "prefers a ground-floor room"
    assert model.created_at == start - timedelta(days=1)
    assert model.google_event_id == "evt-123"
    assert model.flagged is False

    assert isinstance(model.status, AppointmentStatus)
    assert model.status == AppointmentStatus("Booked")
    assert isinstance(model.reminder_choice, ReminderChoice)
    assert model.reminder_choice == ReminderChoice("15_min")
    assert isinstance(model.reminder_status, ReminderStatus)
    assert model.reminder_status == ReminderStatus("Pending")
    assert isinstance(model.google_sync_status, GoogleSyncStatus)
    assert model.google_sync_status == GoogleSyncStatus("Synced")

    # reminder_due_time is derived by the mapper (15_min -> start_time - 15m).
    assert model.reminder_due_time == start - timedelta(minutes=15)


@pytest.mark.req("P-ADR-006")
def test_appointment_from_row_optional_fields_default_none():
    start = _start_time()
    minimal = _appointment_row(
        customer_phone=None,
        note=None,
        google_event_id=None,
        reminder_choice="none",
    )

    model = mappers.appointment_from_row(minimal)

    assert model.customer_phone is None
    assert model.note is None
    assert model.google_event_id is None
    assert model.reminder_due_time is None
    assert model.start_time == start


@pytest.mark.req("P-ADR-006")
@pytest.mark.parametrize(
    ("reminder_choice", "offset"),
    [
        ("15_min", timedelta(minutes=15)),
        ("1_hour", timedelta(hours=1)),
        ("24_hours", timedelta(hours=24)),
        ("none", None),
    ],
)
def test_appointment_reminder_due_time_derivation(reminder_choice, offset):
    start = _start_time()
    model = mappers.appointment_from_row(_appointment_row(reminder_choice=reminder_choice))

    if offset is None:
        assert model.reminder_due_time is None
    else:
        assert model.reminder_due_time == start - offset


@pytest.mark.req("P-ADR-006")
def test_email_log_from_row():
    scheduled = _start_time()
    sent = scheduled + timedelta(minutes=1)
    model = mappers.email_log_from_row(
        {
            "id": 12,
            "appointment_reference": "APPT-0007",
            "type": "confirmation",
            "recipient": "jane@example.com",
            "scheduled_time": scheduled,
            "sent_time": sent,
            "status": "Sent",
            "attempts": 1,
            "trace_id": TRACE_ID,
        }
    )

    assert isinstance(model, EmailLog)
    assert model.id == 12
    assert model.appointment_reference == "APPT-0007"
    assert model.recipient == "jane@example.com"
    assert model.scheduled_time == scheduled
    assert model.sent_time == sent
    assert model.attempts == 1

    assert isinstance(model.type, EmailLogType)
    assert model.type == EmailLogType("confirmation")
    assert isinstance(model.status, EmailLogStatus)
    assert model.status == EmailLogStatus("Sent")

    assert model.trace_id == TRACE_ID


@pytest.mark.req("X1")
@pytest.mark.parametrize("trace_id", [None, TRACE_ID])
def test_email_log_round_trip(trace_id):
    model = mappers.email_log_from_row(
        {
            "id": 12,
            "appointment_reference": None,
            "type": "reminder",
            "recipient": "jane@example.com",
            "scheduled_time": _start_time(),
            "sent_time": None,
            "status": "Skipped",
            "attempts": 0,
            "trace_id": trace_id,
        }
    )

    assert model.trace_id == trace_id


@pytest.mark.req("P-ADR-006")
def test_settings_from_row():
    model = mappers.settings_from_row(
        {
            "business_timezone": "Europe/London",
            "slot_length_minutes": 30,
            "business_phone": "07123 456789",
            "business_address": "1 High Street",
            "owner_notification_email": "owner@example.com",
        }
    )

    assert isinstance(model, Settings)
    assert model.business_timezone == "Europe/London"
    assert model.slot_length_minutes == 30
    assert model.business_phone == "07123 456789"
    assert model.business_address == "1 High Street"
    assert model.owner_notification_email == "owner@example.com"


# Placeholders, not credentials (kept out of keyword-named literals for detect-secrets).
_STORED_HASH = "x" * 16
_STORED_TOTP = "y" * 16


@pytest.mark.req("P-ADR-006")
def test_owner_account_from_row():
    locked = _start_time()
    model = mappers.owner_account_from_row(
        {
            "email": "owner@example.com",
            "password_hash": _STORED_HASH,
            "totp_secret": _STORED_TOTP,
            "failed_login_count": 2,
            "locked_until": locked,
        }
    )

    assert isinstance(model, OwnerAccount)
    assert model.email == "owner@example.com"
    assert model.password_hash == _STORED_HASH
    assert model.totp_secret == _STORED_TOTP
    assert model.failed_login_count == 2
    assert model.locked_until == locked


@pytest.mark.req("P-ADR-006")
def test_owner_account_from_row_locked_until_none():
    model = mappers.owner_account_from_row(
        {
            "email": "owner@example.com",
            "password_hash": _STORED_HASH,
            "totp_secret": _STORED_TOTP,
            "failed_login_count": 0,
            "locked_until": None,
        }
    )

    assert model.locked_until is None


@pytest.mark.req("P-ADR-006")
def test_google_connection_from_row():
    model = mappers.google_connection_from_row(
        {
            "calendar_id": "owner@example.com",
            "oauth_refresh_token": "fake-refresh-token",
            "connection_status": "connected",
        }
    )

    assert isinstance(model, GoogleConnection)
    assert model.calendar_id == "owner@example.com"
    assert model.oauth_refresh_token == "fake-refresh-token"
    assert isinstance(model.connection_status, GoogleConnectionStatus)
    assert model.connection_status == GoogleConnectionStatus("connected")


@pytest.mark.req("P-ADR-006")
def test_google_connection_from_row_token_none():
    model = mappers.google_connection_from_row(
        {
            "calendar_id": "owner@example.com",
            "oauth_refresh_token": None,
            "connection_status": "revoked",
        }
    )

    assert model.oauth_refresh_token is None
    assert model.connection_status == GoogleConnectionStatus("revoked")


@pytest.mark.req("P-ADR-006")
def test_audit_log_from_row():
    occurred = _start_time()
    model = mappers.audit_log_from_row(
        {
            "id": 5,
            "occurred_at": occurred,
            "actor_email": "owner@example.com",
            "event_type": "login",
            "detail": "TOTP accepted",
            "trace_id": TRACE_ID,
        }
    )

    assert isinstance(model, AuditLog)
    assert model.id == 5
    assert model.occurred_at == occurred
    assert model.actor_email == "owner@example.com"
    assert model.detail == "TOTP accepted"
    assert model.trace_id == TRACE_ID

    assert isinstance(model.event_type, AuditEventType)
    assert model.event_type == AuditEventType("login")


@pytest.mark.req("X1")
@pytest.mark.parametrize("trace_id", [None, TRACE_ID])
def test_audit_log_round_trip(trace_id):
    model = mappers.audit_log_from_row(
        {
            "id": 6,
            "occurred_at": _start_time(),
            "actor_email": "owner@example.com",
            "event_type": "settings_change",
            "detail": None,
            "trace_id": trace_id,
        }
    )

    assert model.trace_id == trace_id
