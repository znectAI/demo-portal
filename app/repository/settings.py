"""Settings row access (S-008, S-013): load, insert and update the single ``settings`` row.

The portal's booking settings live in a one-row, no-surrogate-key table (S-003);
``load_settings`` reads that row and hands it back as the canonical ``Settings``
model via ``settings_from_row``, while ``insert_settings``/``update_settings`` write
it in the caller's open transaction (S-013). Only the repository imports SQLAlchemy
(P-ADR-006 rule 4).
"""

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.canonical.models import Settings
from app.repository import tables
from app.repository.mappers import settings_from_row


def load_settings(conn: Connection) -> Settings | None:
    """Return the single ``settings`` row, or ``None`` when none has been seeded."""
    row = conn.execute(sa.select(tables.settings).limit(1)).mappings().first()
    return None if row is None else settings_from_row(row)


def insert_settings(conn: Connection, s: Settings) -> None:
    """Insert the single ``settings`` row into the caller's open transaction."""
    conn.execute(
        sa.insert(tables.settings).values(
            business_timezone=s.business_timezone,
            slot_length_minutes=s.slot_length_minutes,
            business_phone=s.business_phone,
            business_address=s.business_address,
            owner_notification_email=s.owner_notification_email,
        )
    )


def update_settings(conn: Connection, s: Settings) -> None:
    """Update the single ``settings`` row in the caller's open transaction.

    ``settings`` is a one-row table with no surrogate key, so the update carries no
    ``WHERE`` clause and rewrites that row with the new canonical values.
    """
    conn.execute(
        sa.update(tables.settings).values(
            business_timezone=s.business_timezone,
            slot_length_minutes=s.slot_length_minutes,
            business_phone=s.business_phone,
            business_address=s.business_address,
            owner_notification_email=s.owner_notification_email,
        )
    )
