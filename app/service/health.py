"""Health service: the readiness check (X1 / NFR-7).

The domain layer owns the decision "is the system ready", delegating the probes
to the repository (which owns the database libraries). A ready system needs both
a reachable database and a scheduler heartbeat no older than ``_HEARTBEAT_MAX_AGE``,
so ``/health/ready`` reports the scheduler's last beat (X1). A database that is
unreachable, or a heartbeat that is missing or stale, is not ready.
"""

from datetime import UTC, datetime, timedelta

from app.repository import db, jobs

# A beat older than this means the scheduler has not ticked recently enough (X1 / NFR-7).
_HEARTBEAT_MAX_AGE = timedelta(seconds=60)


def is_ready(database_url: str) -> bool:
    """Return ``True`` when the database answers and the heartbeat is fresh."""
    if not db.ping(database_url):
        return False
    try:
        last_beat = jobs.read_heartbeat(database_url)
    except Exception:
        return False
    if last_beat is None:
        return False
    return datetime.now(UTC) - last_beat <= _HEARTBEAT_MAX_AGE
