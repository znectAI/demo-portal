"""Settings row access (S-008): load the single seeded ``settings`` row.

The portal's booking settings live in a one-row, no-surrogate-key table (S-003);
``load_settings`` reads that row and hands it back as the canonical ``Settings``
model via ``settings_from_row``. Only the repository imports SQLAlchemy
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
