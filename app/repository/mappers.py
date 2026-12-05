"""Row-to-canonical mappers (P-ADR-006).

One mapper per entity turns a database row (an SQLAlchemy Core ``Row`` or any
``Mapping[str, Any]``) into its canonical Pydantic model. Stored ``text`` columns are
converted to their enums, optional columns pass through as ``None``, and
``Appointment.reminder_due_time`` is derived from ``start_time`` and ``reminder_choice``
(never stored, so no column backs it). ``trace_id`` on ``email_log`` and ``audit_log``
round-trips as ``str | None`` (X1).

Mappers take a ``Mapping`` rather than a SQLAlchemy cursor so the read path stays easy to
test with plain dicts; the repository is read-side for ``id``-generated tables.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from app.canonical.enums import (
    AppointmentStatus,
    AuditEventType,
    EmailLogStatus,
    EmailLogType,
    GoogleConnectionStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.canonical.models import (
    Appointment,
    AuditLog,
    EmailLog,
    GoogleConnection,
    OwnerAccount,
    Settings,
)

# reminder_due_time = start_time − offset, per reminder_choice (None for "none").
_REMINDER_OFFSETS: dict[ReminderChoice, timedelta | None] = {
    ReminderChoice.FIFTEEN_MIN: timedelta(minutes=15),
    ReminderChoice.ONE_HOUR: timedelta(hours=1),
    ReminderChoice.TWENTY_FOUR_HOURS: timedelta(hours=24),
    ReminderChoice.NONE: None,
}


def _reminder_due_time(start_time: datetime, reminder_choice: ReminderChoice) -> datetime | None:
    """Derive the reminder's due time from the slot start and the chosen lead time."""
    offset = _REMINDER_OFFSETS[reminder_choice]
    return None if offset is None else start_time - offset


def appointment_from_row(row: Mapping[str, Any]) -> Appointment:
    """Map an ``appointments`` row to ``Appointment``, deriving ``reminder_due_time``."""
    start_time = row["start_time"]
    reminder_choice = ReminderChoice(row["reminder_choice"])
    return Appointment(
        reference=row["reference"],
        start_time=start_time,
        end_time=row["end_time"],
        status=AppointmentStatus(row["status"]),
        customer_name=row["customer_name"],
        customer_email=row["customer_email"],
        customer_phone=row["customer_phone"],
        note=row["note"],
        reminder_choice=reminder_choice,
        reminder_status=ReminderStatus(row["reminder_status"]),
        reminder_due_time=_reminder_due_time(start_time, reminder_choice),
        created_at=row["created_at"],
        google_event_id=row["google_event_id"],
        google_sync_status=GoogleSyncStatus(row["google_sync_status"]),
        flagged=row["flagged"],
    )


def email_log_from_row(row: Mapping[str, Any]) -> EmailLog:
    """Map an ``email_log`` row to ``EmailLog`` (``trace_id`` passes through as-is)."""
    return EmailLog(
        id=row["id"],
        appointment_reference=row["appointment_reference"],
        type=EmailLogType(row["type"]),
        recipient=row["recipient"],
        scheduled_time=row["scheduled_time"],
        sent_time=row["sent_time"],
        status=EmailLogStatus(row["status"]),
        attempts=row["attempts"],
        trace_id=row["trace_id"],
    )


def settings_from_row(row: Mapping[str, Any]) -> Settings:
    """Map the single ``settings`` row to ``Settings`` (no surrogate key to map)."""
    return Settings(
        business_timezone=row["business_timezone"],
        slot_length_minutes=row["slot_length_minutes"],
        business_phone=row["business_phone"],
        business_address=row["business_address"],
        owner_notification_email=row["owner_notification_email"],
    )


def owner_account_from_row(row: Mapping[str, Any]) -> OwnerAccount:
    """Map an ``owner_account`` row to ``OwnerAccount``."""
    return OwnerAccount(
        email=row["email"],
        password_hash=row["password_hash"],
        totp_secret=row["totp_secret"],
        failed_login_count=row["failed_login_count"],
        locked_until=row["locked_until"],
    )


def google_connection_from_row(row: Mapping[str, Any]) -> GoogleConnection:
    """Map a ``google_connection`` row to ``GoogleConnection``."""
    return GoogleConnection(
        calendar_id=row["calendar_id"],
        oauth_refresh_token=row["oauth_refresh_token"],
        connection_status=GoogleConnectionStatus(row["connection_status"]),
    )


def audit_log_from_row(row: Mapping[str, Any]) -> AuditLog:
    """Map an ``audit_log`` row to ``AuditLog`` (``trace_id`` passes through as-is)."""
    return AuditLog(
        id=row["id"],
        occurred_at=row["occurred_at"],
        actor_email=row["actor_email"],
        event_type=AuditEventType(row["event_type"]),
        detail=row["detail"],
        trace_id=row["trace_id"],
    )
