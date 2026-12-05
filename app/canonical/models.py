"""The canonical model's six entities (P-ADR-002).

These Pydantic models mirror ``specs/architecture/model/canonical.yaml`` exactly: the
same field names, the same required sets, and the same enum value lists. Times are
``datetime`` and are stored/handled as UTC (R-SRC-6); the derived field
``Appointment.reminder_due_time`` is a plain optional field here — the repository mapper
computes it from ``start_time`` and ``reminder_choice``, never the model.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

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


class Appointment(BaseModel):
    """One booked (or since-cancelled) appointment."""

    reference: str
    start_time: datetime
    end_time: datetime
    status: AppointmentStatus
    customer_name: str
    customer_email: str
    customer_phone: str | None = None
    note: str | None = None
    reminder_choice: ReminderChoice
    reminder_status: ReminderStatus
    reminder_due_time: datetime | None = None
    created_at: datetime
    google_event_id: str | None = None
    google_sync_status: GoogleSyncStatus
    flagged: bool


class EmailLog(BaseModel):
    """One email the portal queued or sent."""

    id: int
    appointment_reference: str | None = None
    type: EmailLogType
    recipient: str
    scheduled_time: datetime
    sent_time: datetime | None = None
    status: EmailLogStatus
    attempts: int
    trace_id: str | None = None


class Settings(BaseModel):
    """The owner's booking settings (single row, no surrogate key)."""

    business_timezone: str
    slot_length_minutes: Literal[15, 30, 45, 60]
    business_phone: str
    business_address: str
    owner_notification_email: str


class OwnerAccount(BaseModel):
    """The owner's login account."""

    email: str
    password_hash: str
    totp_secret: str
    failed_login_count: int
    locked_until: datetime | None = None


class GoogleConnection(BaseModel):
    """The single Google Calendar the portal writes bookings back to."""

    calendar_id: str
    oauth_refresh_token: str | None = None
    connection_status: GoogleConnectionStatus


class AuditLog(BaseModel):
    """A record of an attributable owner or privacy action."""

    id: int
    occurred_at: datetime
    actor_email: str
    event_type: AuditEventType
    detail: str | None = None
    trace_id: str | None = None
