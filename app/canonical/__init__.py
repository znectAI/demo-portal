"""The canonical model (P-ADR-002): the six entities and their eight enums.

``spec_check`` reads the six model classes and the conformance test reads the eight
enums from this package, so both are re-exported here under their canonical names.
"""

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

__all__ = [
    "Appointment",
    "EmailLog",
    "Settings",
    "OwnerAccount",
    "GoogleConnection",
    "AuditLog",
    "AppointmentStatus",
    "ReminderChoice",
    "ReminderStatus",
    "GoogleSyncStatus",
    "EmailLogType",
    "EmailLogStatus",
    "GoogleConnectionStatus",
    "AuditEventType",
]
