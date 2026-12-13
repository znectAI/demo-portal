"""Google-connection row access (S-014): the connect flow's single write.

Only the connect flow writes ``google_connection`` (the O2 screen reads it through
``load_google_connection`` in ``app/repository/owner_settings.py``). This module owns
the upsert: insert one row, or — on a conflict on the ``calendar_id`` primary key —
update ``oauth_refresh_token``/``connection_status`` in place, so a reconnect never
creates a second row (AC2). The write runs in the caller's open transaction, like every
other repository write. Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection

from app.canonical.enums import GoogleConnectionStatus
from app.repository import tables


def upsert_google_connection(
    conn: Connection,
    *,
    calendar_id: str,
    oauth_refresh_token: str,
    connection_status: GoogleConnectionStatus,
) -> None:
    """Insert a ``google_connection`` row, or update it on a ``calendar_id`` conflict.

    The token handed in here is already opaque/encrypted (the service encrypts it), so
    the repository stores it unchanged. On reconnect the conflict on the ``calendar_id``
    primary key rewrites ``oauth_refresh_token``/``connection_status`` rather than
    inserting a second row (AC2).
    """
    stmt = pg_insert(tables.google_connection).values(
        calendar_id=calendar_id,
        oauth_refresh_token=oauth_refresh_token,
        connection_status=connection_status.value,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[tables.google_connection.c.calendar_id],
        set_={
            "oauth_refresh_token": stmt.excluded.oauth_refresh_token,
            "connection_status": stmt.excluded.connection_status,
        },
    )
    conn.execute(stmt)


def set_status_if_connected(
    conn: Connection,
    *,
    status: GoogleConnectionStatus,
) -> bool:
    """Transition a ``connected`` connection to ``status``; report whether it did.

    The ``WHERE connection_status = 'connected'`` guard makes this the once-per-episode
    latch behind the revocation alert: only the first call flips the status (and returns
    ``True``), while already-``revoked``/``expired`` rows (and a missing row) return
    ``False``. Runs in the caller's open transaction, like every repository write.
    """
    result = conn.execute(
        sa.update(tables.google_connection)
        .where(
            tables.google_connection.c.connection_status == GoogleConnectionStatus.CONNECTED.value
        )
        .values(connection_status=status.value)
    )
    return result.rowcount > 0
