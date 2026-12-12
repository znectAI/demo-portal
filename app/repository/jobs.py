"""Job-integrity repository (P7): the advisory lock that keeps scheduled jobs single-flight.

``try_advisory_lock`` takes a session-scoped Postgres advisory lock keyed on
``hashtext(job_name)`` over one connection and yields whether it was acquired;
the unlock runs in a ``finally`` so the lock is always released — on success and
on failure — and is never held by a connection returned to the pool. A second
run attempting the same job name while the first is inside its block therefore
sees ``False`` (the job logs "skipped" and returns).

Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.repository import tables
from app.repository.db import engine

_LOCK_SQL = "SELECT pg_try_advisory_lock(hashtext(:job_name))"
_UNLOCK_SQL = "SELECT pg_advisory_unlock(hashtext(:job_name))"

# The scheduler heartbeat row is fixed at this id, so write/read hit one row.
_HEARTBEAT_ID = 1


@contextmanager
def try_advisory_lock(database_url: str, job_name: str) -> Iterator[bool]:
    """Yield ``True`` when this process takes the job's advisory lock, else ``False``.

    The lock is scoped to the job name via ``hashtext`` (P7 "one run at a time")
    and is session-scoped, not transaction-scoped, so it survives the implicit
    transaction around each statement. ``pg_advisory_unlock`` runs in a
    ``finally``, freeing the lock when the block exits normally or raises, and
    before the connection is released back to the pool.
    """
    with engine(database_url).connect() as conn:
        acquired = conn.execute(sa.text(_LOCK_SQL), {"job_name": job_name}).scalar_one()
        try:
            yield bool(acquired)
        finally:
            if acquired:
                conn.execute(sa.text(_UNLOCK_SQL), {"job_name": job_name})


def write_heartbeat(database_url: str, now: datetime) -> None:
    """Record ``now`` as the scheduler's last beat in the single-row heartbeat table.

    The row is fixed at ``id = 1``; an insert that collides with an existing beat
    rewrites ``last_beat_at`` in place, so the table always holds at most one row.
    """
    stmt = pg_insert(tables.scheduler_heartbeat).values(id=_HEARTBEAT_ID, last_beat_at=now)
    stmt = stmt.on_conflict_do_update(
        index_elements=[tables.scheduler_heartbeat.c.id],
        set_={"last_beat_at": stmt.excluded.last_beat_at},
    )
    with engine(database_url).connect() as conn:
        with conn.begin():
            conn.execute(stmt)


def read_heartbeat(database_url: str) -> datetime | None:
    """Return the scheduler's last beat, or ``None`` when no beat has been written."""
    stmt = sa.select(tables.scheduler_heartbeat.c.last_beat_at).where(
        tables.scheduler_heartbeat.c.id == _HEARTBEAT_ID
    )
    with engine(database_url).connect() as conn:
        return conn.execute(stmt).scalar_one_or_none()
