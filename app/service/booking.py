"""Booking command service (S-010, S4): ``book`` and ``load_google_credentials``.

``book`` is the P2 confirm command. It validates the customer fields (AC6), enforces the
INV-2 window (2 h–30 d), the INV-3 limit (at most 2 upcoming Booked appointments per
email, case-insensitive) and the busy-overlap re-check, then saves the appointment as
``Booked`` with a unique ``APT-NNNN`` reference in one transaction with two outbox rows
— the confirmation email and the Google Calendar event, both under the ~24 h retry policy
(AC14). A duplicate-Booked-start (INV-1) turns into ``SlotTakenError``; a busy overlap
with the caller's cached/fresh intervals does too. ``load_google_credentials`` returns the
decrypted calendar credentials only for a ``connected`` row, so a revoked/disconnected or
undecryptable token reads as ``None`` (the bridge treats that as "not connected").

The service never imports SQLAlchemy or httpx (P-ADR-006 rule 4); it talks to the
repository and the mapping layer only.
"""

import re
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta

from app.canonical.enums import (
    AppointmentStatus,
    GoogleConnectionStatus,
    GoogleSyncStatus,
    ReminderChoice,
    ReminderStatus,
)
from app.canonical.models import Appointment
from app.mapping.email_service import to_confirmation_email
from app.mapping.google_calendar import to_google_event
from app.repository import db
from app.repository import outbox as outbox_repo
from app.repository import owner_settings as owner_settings_repo
from app.repository import settings as settings_repo
from app.repository.appointments import (
    AppointmentConflict,
    count_upcoming_booked,
    insert_appointment,
    next_reference,
)
from app.repository.outbox import RetryPolicy
from app.service.secret_crypto import decrypt_secret
from app.service.slot_list import SettingsNotFound

# INV-2 (R-RULE-4): a booking must start at least 2 hours out and no more than 30 days.
_LEAD = timedelta(hours=2)
_WINDOW = timedelta(days=30)

# Validation bounds (canonical.yaml): name 2–100, note ≤ 500, a well-formed email.
_NAME_MIN = 2
_NAME_MAX = 100
_NOTE_MAX = 500
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# INV-3 (R-RULE-8): at most 2 upcoming Booked appointments per email address.
_UPCOMING_LIMIT = 2

# AC14: the confirmation email and Google event are retried for ~24 h on a
# 1→30-minute capped exponential schedule (NFR-4). 50 attempts at 60 s base cover
# 2^0+…+2^49 seconds, far past the 24 h window; the cap keeps each delay ≤ 30 minutes.
_RETRY_24H = RetryPolicy(max_attempts=50)

_EMAIL_CHANNEL = "email"
_GOOGLE_CALENDAR_CHANNEL = "google_calendar"
_PRIMARY_CALENDAR = "primary"


@dataclass(frozen=True)
class BookingCommand:
    """The form fields the confirm step submits (canonical snake_case names).

    ``start_time`` is the chosen slot's start as an aware UTC instant; the service
    derives ``end_time`` from the stored slot length, so the command carries no
    ``end_time``.
    """

    customer_name: str
    customer_email: str
    customer_phone: str | None
    note: str | None
    reminder_choice: ReminderChoice
    start_time: datetime


@dataclass(frozen=True)
class BookingResult:
    """The saved appointment and the ids of the two outbox rows written beside it."""

    appointment: Appointment
    email_outbox_id: int
    google_outbox_id: int


@dataclass(frozen=True)
class GoogleCalendarCredentials:
    """The decrypted calendar credentials for a connected Google Calendar row."""

    calendar_id: str
    refresh_token: str


class BookingError(Exception):
    """Base for booking-command failures."""


class BookingInvalidError(BookingError):
    """The customer fields are not saveable; ``errors`` carries ``(field, code)`` pairs."""

    def __init__(self, errors: list[tuple[str, str]]) -> None:
        super().__init__(f"invalid booking: {errors}")
        self.errors = errors


class SlotUnavailableError(BookingError):
    """The slot falls outside INV-2's 2 h–30 d window."""


class SlotTakenError(BookingError):
    """The slot was just taken (INV-1 index) or overlaps a busy interval (INV-1/busy)."""


class EmailLimitReachedError(BookingError):
    """The email already holds 2 upcoming Booked appointments (INV-3)."""


def _validate(command: BookingCommand) -> list[tuple[str, str]]:
    """Return ``(field, code)`` pairs for every invalid field (empty when valid)."""
    errors: list[tuple[str, str]] = []
    if not (_NAME_MIN <= len(command.customer_name) <= _NAME_MAX):
        errors.append(("customer_name", "length"))
    if not _EMAIL_RE.match(command.customer_email):
        errors.append(("customer_email", "invalid_email"))
    if command.note is not None and len(command.note) > _NOTE_MAX:
        errors.append(("note", "too_long"))
    return errors


def book(
    database_url: str,
    command: BookingCommand,
    now: datetime,
    *,
    busy: tuple = (),
) -> BookingResult:
    """Confirm a booking: validate, re-check, then save in one transaction.

    Raises ``BookingInvalidError`` for unsaveable fields, ``SlotUnavailableError``
    outside the INV-2 window, ``EmailLimitReachedError`` past the INV-3 limit,
    ``SlotTakenError`` when the slot overlaps a busy interval or an INV-1 duplicate,
    all without writing anything. On success the appointment and its two outbox rows
    commit together.
    """
    errors = _validate(command)
    if errors:
        raise BookingInvalidError(errors)

    with db.transaction(database_url) as conn:
        settings = settings_repo.load_settings(conn)
        if settings is None:
            raise SettingsNotFound("no settings row has been seeded")

        end_time = command.start_time + timedelta(minutes=settings.slot_length_minutes)

        # INV-2: 2 h lead and no more than 30 days ahead of ``now``.
        if command.start_time < now + _LEAD or command.start_time > now + _WINDOW:
            raise SlotUnavailableError(f"slot {command.start_time} is outside the 2 h–30 d window")

        # INV-3: at most 2 upcoming Booked appointments per email (case-insensitive).
        if count_upcoming_booked(conn, command.customer_email, now) >= _UPCOMING_LIMIT:
            raise EmailLimitReachedError(
                f"{command.customer_email} already has 2 upcoming appointments"
            )

        # The confirm re-check: any cached/fresh busy interval overlapping the slot
        # means someone else just took it.
        if any(command.start_time < b.end and end_time > b.start for b in busy):
            raise SlotTakenError(f"slot {command.start_time} is busy")

        reference = next_reference(conn)
        appointment = Appointment(
            reference=reference,
            start_time=command.start_time,
            end_time=end_time,
            status=AppointmentStatus.BOOKED,
            customer_name=command.customer_name,
            customer_email=command.customer_email,
            customer_phone=command.customer_phone,
            note=command.note,
            reminder_choice=command.reminder_choice,
            reminder_status=ReminderStatus.PENDING,
            created_at=now,
            google_event_id=None,
            google_sync_status=GoogleSyncStatus.PENDING,
            flagged=False,
        )
        try:
            insert_appointment(conn, appointment)
        except AppointmentConflict as exc:
            raise SlotTakenError(
                f"a Booked appointment already occupies {command.start_time}"
            ) from exc

        email_outbox_id = outbox_repo.insert(
            conn,
            channel=_EMAIL_CHANNEL,
            idempotency_key=f"confirmation:{reference}",
            payload={
                "type": "confirmation",
                "appointment_reference": reference,
                "recipient": command.customer_email,
                # canonical.yaml: EmailLog.scheduled_time is when the email was *due*, UTC —
                # for a confirmation email that is the booking instant (``now``), not the
                # appointment start.
                "scheduled_time": now.astimezone(UTC).isoformat(),
                "email": asdict(
                    to_confirmation_email(
                        appointment=appointment,
                        timezone=settings.business_timezone,
                        business_phone=settings.business_phone,
                    )
                ),
            },
            retry=_RETRY_24H,
            now=now,
        )

        google_outbox_id = outbox_repo.insert(
            conn,
            channel=_GOOGLE_CALENDAR_CHANNEL,
            idempotency_key=reference,
            payload={
                "calendar_id": _PRIMARY_CALENDAR,
                "event": to_google_event(appointment),
            },
            retry=_RETRY_24H,
            now=now,
        )

    return BookingResult(
        appointment=appointment,
        email_outbox_id=email_outbox_id,
        google_outbox_id=google_outbox_id,
    )


def load_google_credentials(
    database_url: str,
    encryption_key: str,
) -> GoogleCalendarCredentials | None:
    """Return the decrypted calendar credentials, or ``None`` when not connected.

    ``None`` covers every "use the cached busy data" state: no connection row, a
    disconnected (revoked/expired) row, a missing token, or a token that cannot be
    decrypted with ``encryption_key``.
    """
    with db.transaction(database_url) as conn:
        connection = owner_settings_repo.load_google_connection(conn)

    if connection is None or connection.connection_status != GoogleConnectionStatus.CONNECTED:
        return None
    if not connection.oauth_refresh_token:
        return None
    try:
        refresh_token = decrypt_secret(encryption_key, connection.oauth_refresh_token)
    except ValueError:
        return None
    return GoogleCalendarCredentials(
        calendar_id=connection.calendar_id,
        refresh_token=refresh_token,
    )
