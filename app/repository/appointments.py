"""Appointment row access (S-010, S1): the reference sequence, inserts and INV-1/INV-3 reads.

``next_reference`` pulls the next ``APT-NNNN`` reference from ``appointment_reference_seq``;
``insert_appointment`` persists every stored column of the canonical ``Appointment`` and
translates the INV-1 duplicate-Booked-start ``IntegrityError`` into ``AppointmentConflict``;
``count_upcoming_booked`` counts only Booked, still-upcoming slots case-insensitively
(INV-3: at most 2 upcoming Booked appointments per email); ``load_booked_intervals``
returns the Booked start/end pairs within a window (for merging into the slot list); and
``count_created_between`` / ``count_created_cancelled_between`` / ``count_scheduled_between``
are the three daily-update counts (UC-003, S1) over ``created_at`` / ``start_time``;
``load_synced_booked`` (S-016) lists the not-ended Synced Booked rows to poll for
deleted/moved events, and ``mark_cancelled`` (S-016) flips only ``status``.

``reminder_due_time`` is derived from ``start_time`` and ``reminder_choice`` and never
stored, so it has no column here. Only the repository imports SQLAlchemy (P-ADR-006
rule 4).
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from app.canonical.enums import AppointmentStatus, GoogleSyncStatus
from app.canonical.models import Appointment
from app.repository import tables
from app.repository.mappers import appointment_from_row
from app.repository.retention import REMOVED

# The standalone Postgres sequence created by migration 0004.
_REFERENCE_SEQ = sa.Sequence("appointment_reference_seq")


class AppointmentConflict(Exception):
    """A Booked appointment already occupies the requested slot (INV-1)."""


def next_reference(conn: Connection) -> str:
    """Return the next zero-padded ``APT-NNNN`` reference from the sequence."""
    value = conn.execute(sa.select(_REFERENCE_SEQ.next_value())).scalar_one()
    return f"APT-{value:04d}"


def insert_appointment(conn: Connection, appointment: Appointment) -> None:
    """Insert one appointment row into the caller's open transaction.

    Every stored column is mapped from the canonical model; ``reminder_due_time`` is
    derived and never stored. The INV-1 partial unique index (one Booked start) turns a
    duplicate-slot ``IntegrityError`` into ``AppointmentConflict``.
    """
    try:
        conn.execute(
            sa.insert(tables.appointments).values(
                reference=appointment.reference,
                start_time=appointment.start_time,
                end_time=appointment.end_time,
                status=appointment.status.value,
                customer_name=appointment.customer_name,
                customer_email=appointment.customer_email,
                customer_phone=appointment.customer_phone,
                note=appointment.note,
                reminder_choice=appointment.reminder_choice.value,
                reminder_status=appointment.reminder_status.value,
                created_at=appointment.created_at,
                google_event_id=appointment.google_event_id,
                google_sync_status=appointment.google_sync_status.value,
                flagged=appointment.flagged,
            )
        )
    except IntegrityError as exc:
        raise AppointmentConflict(
            f"a Booked appointment already occupies {appointment.start_time}"
        ) from exc


def mark_google_synced(conn: Connection, reference: str, event_id: str) -> None:
    """Record a successful Google Calendar send for ``reference`` (UC-001.AC3).

    Sets ``google_event_id`` to the created/existing Google event id and
    ``google_sync_status`` to ``Synced``. The update runs in the caller's open
    transaction and only touches the row whose ``reference`` matches.
    """
    conn.execute(
        sa.update(tables.appointments)
        .where(tables.appointments.c.reference == reference)
        .values(
            google_event_id=event_id,
            google_sync_status=GoogleSyncStatus.SYNCED.value,
        )
    )


def mark_google_failed(conn: Connection, reference: str) -> None:
    """Mark the appointment ``Failed`` after the Google event never got created (UC-001.AC8).

    Only ``google_sync_status`` changes; ``google_event_id`` is left as-is (still NULL)
    because no event ever existed.
    """
    conn.execute(
        sa.update(tables.appointments)
        .where(tables.appointments.c.reference == reference)
        .values(google_sync_status=GoogleSyncStatus.FAILED.value)
    )


def count_upcoming_booked(conn: Connection, email: str, now: datetime) -> int:
    """Count Booked, still-upcoming appointments for ``email`` (INV-3).

    Matching is case-insensitive (UC-007), and only slots starting at or after ``now``
    count as upcoming — a cancelled or already-taken-place appointment frees a slot.
    """
    stmt = (
        sa.select(sa.func.count())
        .select_from(tables.appointments)
        .where(
            tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            sa.func.lower(tables.appointments.c.customer_email) == email.lower(),
            tables.appointments.c.start_time >= now,
        )
    )
    return conn.execute(stmt).scalar_one()


def count_created_between(conn: Connection, since: datetime, until: datetime) -> int:
    """Count appointments created in ``[since, until)``, regardless of status.

    The previous-local-day count for the daily update (UC-003): the creation instant
    decides which day a booking belongs to, so a later-cancelled booking still counts.
    """
    stmt = (
        sa.select(sa.func.count())
        .select_from(tables.appointments)
        .where(
            tables.appointments.c.created_at >= since,
            tables.appointments.c.created_at < until,
        )
    )
    return conn.execute(stmt).scalar_one()


def count_created_cancelled_between(conn: Connection, since: datetime, until: datetime) -> int:
    """Count appointments created in ``[since, until)`` whose status is Cancelled.

    The subset of the previous-local-day count that has since been cancelled,
    shown separately in the daily update (R-RULE-11).
    """
    stmt = (
        sa.select(sa.func.count())
        .select_from(tables.appointments)
        .where(
            tables.appointments.c.status == AppointmentStatus.CANCELLED.value,
            tables.appointments.c.created_at >= since,
            tables.appointments.c.created_at < until,
        )
    )
    return conn.execute(stmt).scalar_one()


def count_scheduled_between(conn: Connection, since: datetime, until: datetime) -> int:
    """Count Booked appointments whose ``start_time`` falls in ``[since, until)``.

    Only Booked rows are scheduled for the day; a Cancelled slot is free (INV-1), so it
    is not counted.
    """
    stmt = (
        sa.select(sa.func.count())
        .select_from(tables.appointments)
        .where(
            tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            tables.appointments.c.start_time >= since,
            tables.appointments.c.start_time < until,
        )
    )
    return conn.execute(stmt).scalar_one()


def load_booked_intervals(
    conn: Connection,
    since: datetime,
    until: datetime,
) -> list[tuple[datetime, datetime]]:
    """Return the Booked ``(start_time, end_time)`` pairs within ``[since, until)``.

    Only Booked rows count as busy; a Cancelled slot may be re-booked (INV-1).
    """
    stmt = (
        sa.select(tables.appointments.c.start_time, tables.appointments.c.end_time)
        .where(
            tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            tables.appointments.c.start_time >= since,
            tables.appointments.c.start_time < until,
        )
        .order_by(tables.appointments.c.start_time)
    )
    return [(row.start_time, row.end_time) for row in conn.execute(stmt)]


def load_synced_booked(conn: Connection, now: datetime) -> list[Appointment]:
    """Return the not-ended Booked+Synced appointments whose event should be polled (S-016).

    Only rows that still hold a ``google_event_id`` and have not ended
    (``end_time > now``) are candidates for the event-status poll: a Synced, not-yet-
    ended Booked appointment whose event may since have been cancelled or moved in
    Google Calendar. Rows are mapped via ``appointment_from_row`` and ordered by
    ``reference`` so the poll runs in a stable order.
    """
    stmt = (
        sa.select(tables.appointments)
        .where(
            tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            tables.appointments.c.google_sync_status == GoogleSyncStatus.SYNCED.value,
            tables.appointments.c.google_event_id.is_not(None),
            tables.appointments.c.end_time > now,
        )
        .order_by(tables.appointments.c.reference)
    )
    return [appointment_from_row(row) for row in conn.execute(stmt).mappings()]


def load_by_email(conn: Connection, email: str) -> list[Appointment]:
    """Return every appointment for ``email`` (case-insensitive), in slot order (S-023).

    Matching is case-insensitive (UC-007) and rows whose ``customer_email`` is the fixed
    anonymisation marker never match, so a search after a privacy delete finds nothing.
    Ordering is ``start_time`` ascending then ``reference`` so the tie-break is stable.
    """
    stmt = (
        sa.select(tables.appointments)
        .where(
            sa.func.lower(tables.appointments.c.customer_email) == email.lower(),
            tables.appointments.c.customer_email != REMOVED,
        )
        .order_by(tables.appointments.c.start_time, tables.appointments.c.reference)
    )
    return [appointment_from_row(row) for row in conn.execute(stmt).mappings()]


def mark_cancelled(conn: Connection, reference: str) -> None:
    """Flip only ``status`` to Cancelled for ``reference`` (S-016).

    The INV-1 partial unique index (one Booked start) and every ``status='Booked'``
    filter release the slot once the status leaves Booked, so no other column changes:
    ``google_sync_status`` stays ``Synced``, ``reminder_status``/``flagged`` and the
    times are untouched — the reminder job (S-017) and flag list skip Cancelled by
    ``status``.
    """
    conn.execute(
        sa.update(tables.appointments)
        .where(tables.appointments.c.reference == reference)
        .values(status=AppointmentStatus.CANCELLED.value)
    )
