"""Database connection for the repository layer (SQLAlchemy Core + psycopg).

Only the repository owns the database libraries (P-ADR-006 rule 4). The engine
is built lazily — importing this module never touches the network — and
``ping`` is the X1 readiness probe: it runs ``SELECT 1`` against Postgres and
reports ``False`` on any connection error.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine

# The readiness probe must fail fast rather than hang on an unreachable host.
_CONNECT_TIMEOUT_SECONDS = 2


@cache
def engine(database_url: str) -> Engine:
    """Return a lazily-built SQLAlchemy engine for ``database_url``."""
    return create_engine(database_url, connect_args={"connect_timeout": _CONNECT_TIMEOUT_SECONDS})


def ping(database_url: str) -> bool:
    """Return ``True`` when Postgres answers ``SELECT 1``, ``False`` otherwise.

    The engine is built on first use and reused for later probes against the
    same URL; a failure never raises — the callers (the readiness chain) turn a
    ``False`` into a ``503 not ready``.
    """
    try:
        with engine(database_url).connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


@contextmanager
def transaction(database_url: str) -> Iterator[Connection]:
    """Run a unit of work in one transaction, committing only on success.

    Yields the open connection so repository write functions can run their
    statements inside the caller's transaction; the block commits when it exits
    normally and rolls everything back when it raises.
    """
    with engine(database_url).connect() as conn:
        with conn.begin():
            yield conn
