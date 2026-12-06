"""Settings-screen reads (S-013): the Google connection and the flagged-count.

Two reads back the owner's O2 settings screen: ``load_google_connection`` returns the
single ``google_connection`` row (or ``None`` before the connect flow runs) and
``count_flagged_upcoming`` counts the Booked-and-flagged appointments at or after
``now``. Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.canonical.enums import AppointmentStatus
from app.canonical.models import GoogleConnection
from app.repository import tables
from app.repository.mappers import google_connection_from_row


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
