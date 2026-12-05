"""Server-side session-row access (S-007, X3): create, load and touch.

The browser holds the opaque session id; the row key is ``id_hash`` (its SHA-256 hex).
``create_session`` writes a row in the caller's open transaction, ``load_session`` reads
it back, and ``touch_session`` refreshes ``last_seen_at`` for the idle expiry. Only the
repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.repository import tables


@dataclass(frozen=True)
class SessionRow:
    """One ``sessions`` row as the repository exposes it to the service layer."""

    id_hash: str
    account_email: str
    role: str
    csrf_token: str
    created_at: datetime
    last_seen_at: datetime


def _to_session(row: Mapping[str, Any]) -> SessionRow:
    """Turn a database row mapping into ``SessionRow``."""
    return SessionRow(
        id_hash=row["id_hash"],
        account_email=row["account_email"],
        role=row["role"],
        csrf_token=row["csrf_token"],
        created_at=row["created_at"],
        last_seen_at=row["last_seen_at"],
    )


def create_session(conn: Connection, row: SessionRow) -> None:
    """Write one session row into the caller's open transaction."""
    conn.execute(
        sa.insert(tables.sessions).values(
            id_hash=row.id_hash,
            account_email=row.account_email,
            role=row.role,
            csrf_token=row.csrf_token,
            created_at=row.created_at,
            last_seen_at=row.last_seen_at,
        )
    )


def load_session(conn: Connection, id_hash: str) -> SessionRow | None:
    """Return the session for ``id_hash``, or ``None`` when none exists."""
    stmt = sa.select(tables.sessions).where(tables.sessions.c.id_hash == id_hash)
    row = conn.execute(stmt).mappings().first()
    return None if row is None else _to_session(row)


def touch_session(conn: Connection, id_hash: str, last_seen_at: datetime) -> None:
    """Refresh the idle-expiry clock (``last_seen_at``) for a session row."""
    conn.execute(
        sa.update(tables.sessions)
        .where(tables.sessions.c.id_hash == id_hash)
        .values(last_seen_at=last_seen_at)
    )
