"""Privacy-request service (S-023, S2): search, export and delete for UC-007.

The O3 screen's backend: ``search`` lists one customer's appointments (any status,
case-insensitive email) and reports whether a delete is currently possible;
``export_appointments`` returns the same list for the CSV downloader; ``delete``
anonymises every appointment via the S-021 transform, deletes the email-log rows and
audits the action in one transaction — or raises ``DeleteBlocked`` without writing
anything while an upcoming Booked appointment remains.

Every action writes one ``privacy_search`` / ``privacy_export`` / ``privacy_delete``
audit row whose ``detail`` is the appointment count (a string, X2 "counts for bulk
actions"). The actor is the owner, so the customer's email never enters the audit log.
The service owns the decisions and delegates all reads/writes to the repository through
``db.transaction``; it never imports the database libraries (P-ADR-006 rule 4).
"""

from dataclasses import dataclass
from datetime import datetime

from app.canonical.enums import AppointmentStatus, AuditEventType
from app.canonical.models import Appointment
from app.repository import audit, db
from app.repository.appointments import load_by_email
from app.repository.email_log import delete_by_recipient
from app.repository.retention import anonymise_appointments_in

# UC-007.AC4: the fixed refusal the owner sees while an upcoming Booked appointment
# remains — the delete must be done in Google Calendar first (EX-WEB-20).
DELETE_BLOCKED_MESSAGE = (
    "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete."
)


class DeleteBlocked(Exception):
    """The email still has an upcoming Booked appointment, so the delete is refused."""

    def __init__(self, message: str = DELETE_BLOCKED_MESSAGE) -> None:
        super().__init__(message)


@dataclass(frozen=True)
class PrivacySearch:
    """The result of a privacy search: the matches plus the delete gate."""

    appointments: list[Appointment]
    can_delete: bool
    delete_blocked_reason: str | None


@dataclass(frozen=True)
class DeleteResult:
    """What a successful privacy delete changed."""

    anonymised_count: int
    email_log_deleted: int


def _is_upcoming(appointment: Appointment, now: datetime) -> bool:
    """An appointment blocks deletion while it is Booked and has not yet started."""
    return appointment.status == AppointmentStatus.BOOKED and appointment.start_time >= now


def _blocked_reason(appointments: list[Appointment], now: datetime) -> str | None:
    """The EX-WEB-20 refusal when any match is upcoming, else ``None``."""
    if any(_is_upcoming(a, now) for a in appointments):
        return DELETE_BLOCKED_MESSAGE
    return None


def search(database_url: str, email: str, actor_email: str, now: datetime) -> PrivacySearch:
    """Find every appointment for ``email`` (case-insensitive) and the delete gate.

    The rows come back in slot order (``start_time`` then ``reference``) and already
    exclude anonymised rows, so a search after a delete finds nothing.
    """
    with db.transaction(database_url) as conn:
        appointments = load_by_email(conn, email)
        audit.record(
            conn,
            actor_email=actor_email,
            event_type=AuditEventType.PRIVACY_SEARCH,
            detail=str(len(appointments)),
        )

    reason = _blocked_reason(appointments, now)
    return PrivacySearch(
        appointments=appointments,
        can_delete=reason is None,
        delete_blocked_reason=reason,
    )


def export_appointments(database_url: str, email: str, actor_email: str) -> list[Appointment]:
    """Return every appointment for ``email`` (any status) for the CSV download.

    Audits the export with the appointment count; the api layer serialises the rows,
    so the service only returns the canonical appointments.
    """
    with db.transaction(database_url) as conn:
        appointments = load_by_email(conn, email)
        audit.record(
            conn,
            actor_email=actor_email,
            event_type=AuditEventType.PRIVACY_EXPORT,
            detail=str(len(appointments)),
        )
    return appointments


def delete(database_url: str, email: str, actor_email: str, now: datetime) -> DeleteResult:
    """Anonymise, delete email-log rows and audit — atomically, or refuse.

    One transaction (X2): if any matching appointment is an upcoming Booked row the
    whole action is refused with ``DeleteBlocked`` and nothing is written; otherwise
    the appointments are anonymised via the S-021 transform, the email-log rows to
    ``email`` are deleted, and a ``privacy_delete`` audit row is written with the
    appointment count (never the customer's email).
    """
    with db.transaction(database_url) as conn:
        appointments = load_by_email(conn, email)
        reason = _blocked_reason(appointments, now)
        if reason is not None:
            raise DeleteBlocked(reason)

        anonymised_count = anonymise_appointments_in(
            conn, references=[a.reference for a in appointments]
        )
        email_log_deleted = delete_by_recipient(conn, email)
        audit.record(
            conn,
            actor_email=actor_email,
            event_type=AuditEventType.PRIVACY_DELETE,
            detail=str(len(appointments)),
        )

    return DeleteResult(anonymised_count=anonymised_count, email_log_deleted=email_log_deleted)
