"""Health service: the readiness check (X1 / NFR-7).

The domain layer owns the decision "is the system ready", delegating the probe
itself to the repository (which owns the database libraries). The scheduler
half of readiness is deferred to the jobs story (S-004+), so ``/ready`` means
"the database answers" until then.
"""

from app.repository import db


def is_ready(database_url: str) -> bool:
    """Return ``True`` when the database answers ``SELECT 1``."""
    return db.ping(database_url)
