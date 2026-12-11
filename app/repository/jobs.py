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

import sqlalchemy as sa

from app.repository.db import engine

_LOCK_SQL = "SELECT pg_try_advisory_lock(hashtext(:job_name))"
_UNLOCK_SQL = "SELECT pg_advisory_unlock(hashtext(:job_name))"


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
