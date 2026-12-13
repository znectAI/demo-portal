"""Repository for the shared busy-time cache (S1, issue-90 / ADR-004).

The owner's Google busy times live in the Postgres ``busy_cache`` table (``id``,
``start_time``, ``end_time``, ``stamped_at``) so the scheduler process's busy-time poll and
the api process's slot list / Confirm fallback read the same data. Each span is a plain
``(start, end)`` pair — the service layer owns the ``BusyInterval`` type and the
5-minute freshness decision, and this layer only moves rows.

Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.repository import tables

LoadResult = tuple[datetime | None, list[tuple[datetime, datetime]]]


def load(conn: Connection) -> LoadResult:
    """Return the current ``(stamped_at, spans)``; ``stamped_at`` is ``None`` when empty.

    ``replace`` stamps every row of one write with the same ``stamped_at``, so the stamp
    is read off any row; spans come back in insertion order as ``(start, end)`` pairs.
    """
    stmt = sa.select(
        tables.busy_cache.c.start_time,
        tables.busy_cache.c.end_time,
        tables.busy_cache.c.stamped_at,
    ).order_by(tables.busy_cache.c.id)
    rows = conn.execute(stmt).all()
    if not rows:
        return None, []
    stamped_at = rows[0].stamped_at
    spans = [(row.start_time, row.end_time) for row in rows]
    return stamped_at, spans


def replace(
    conn: Connection,
    spans: list[tuple[datetime, datetime]],
    stamped_at: datetime,
) -> None:
    """Delete all rows and insert ``spans`` under one ``stamped_at`` (wholesale replace)."""
    conn.execute(sa.delete(tables.busy_cache))
    if spans:
        conn.execute(
            sa.insert(tables.busy_cache),
            [
                {"start_time": start, "end_time": end, "stamped_at": stamped_at}
                for start, end in spans
            ],
        )


def clear(conn: Connection) -> None:
    """Delete every row (drops both the spans and their stamp)."""
    conn.execute(sa.delete(tables.busy_cache))
