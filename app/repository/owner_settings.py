"""Settings-screen reads (S-013, S3): the Google connection, the flagged-count and the list.

Three reads back the owner's O2 settings screen: ``load_google_connection`` returns the
single ``google_connection`` row (or ``None`` before the connect flow runs),
``count_flagged_upcoming`` counts the Booked-and-flagged appointments at or after ``now``
and ``load_flagged_upcoming`` (S-015) returns those rows themselves for the flagged list
(EX-WEB-4). Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.canonical.enums import AppointmentStatus
from app.canonical.models import Appointment, GoogleConnection
from app.repository import tables
from app.repository.mappers import appointment_from_row, google_connection_from_row


def load_google_connection(conn: Connection) -> GoogleConnection | None:
    """Return the single ``google_connection`` row, or ``None`` when none exists."""
    row = conn.execute(sa.select(tables.google_connection).limit(1)).mappings().first()
    return None if row is None else google_connection_from_row(row)


def count_flagged_upcoming(conn: Connection, now: datetime) -> int:
    """Count Booked, flagged appointments whose slot starts at or after ``now``."""
    stmt = (
        sa.select(sa.func.count())
        .select_from(tables.appointments)
        .where(
            tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            tables.appointments.c.flagged.is_(True),
            tables.appointments.c.start_time >= now,
        )
    )
    return conn.execute(stmt).scalar_one()


def load_flagged_upcoming(conn: Connection, now: datetime) -> list[Appointment]:
    """Return the Booked, flagged, still-upcoming appointments (S-015).

    Only rows that are still ``Booked``, carry ``flagged = true`` and start at or after
    ``now`` appear on the owner's "affected appointments" list (UC-005.AC5 / EX-WEB-4).
    Rows are ordered by ``start_time`` then ``reference`` so the list is stable.
    """
    stmt = (
        sa.select(tables.appointments)
        .where(
            tables.appointments.c.status == AppointmentStatus.BOOKED.value,
            tables.appointments.c.flagged.is_(True),
            tables.appointments.c.start_time >= now,
        )
        .order_by(tables.appointments.c.start_time, tables.appointments.c.reference)
    )
    return [appointment_from_row(row) for row in conn.execute(stmt).mappings()]
