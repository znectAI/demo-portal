"""The canonical model's enums (P-ADR-002).

Each is a ``str`` enum so a member compares equal to its stored text value, and the
members mirror exactly the inline ``enum`` value lists of ``canonical.yaml`` (proved by
``tests/test_canonical_conformance.py``).
"""

from enum import StrEnum


class AppointmentStatus(StrEnum):
    """Whether the appointment is live, or was cancelled by the owner."""

    BOOKED = "Booked"
    CANCELLED = "Cancelled"


class ReminderChoice(StrEnum):
    """How far ahead of the appointment the single reminder is due."""

    FIFTEEN_MIN = "15_min"
    ONE_HOUR = "1_hour"
    TWENTY_FOUR_HOURS = "24_hours"
    NONE = "none"


class ReminderStatus(StrEnum):
    """The outcome of sending the one reminder."""

    PENDING = "Pending"
    SENT = "Sent"
    SKIPPED = "Skipped"
    FAILED = "Failed"


class GoogleSyncStatus(StrEnum):
    """Whether the appointment's Google Calendar event has been created."""

    PENDING = "Pending"
    SYNCED = "Synced"
    FAILED = "Failed"


class EmailLogType(StrEnum):
    """The kind of email recorded in the log."""

    CONFIRMATION = "confirmation"
    REMINDER = "reminder"
    DAILY_UPDATE = "daily_update"
    ALERT = "alert"


class EmailLogStatus(StrEnum):
    """The outcome of sending a logged email."""

    SENT = "Sent"
    FAILED = "Failed"
    SKIPPED = "Skipped"


class GoogleConnectionStatus(StrEnum):
    """The state of the owner's Google Calendar connection."""

    CONNECTED = "connected"
    REVOKED = "revoked"
    EXPIRED = "expired"


class AuditEventType(StrEnum):
    """The kind of action an audit-log row records."""

    LOGIN = "login"
    SETTINGS_CHANGE = "settings_change"
    PRIVACY_SEARCH = "privacy_search"
    PRIVACY_EXPORT = "privacy_export"
    PRIVACY_DELETE = "privacy_delete"
