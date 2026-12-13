"""Retention and anonymisation rules (S-021, X4 / ADR-002).

The four ``RETENTION_RULES`` mirror the retention lines in
``specs/architecture/persistence.yaml`` and are the single source of truth for what
"retention" means for each table: anonymise appointments 12 months after ``start_time``
(name/email → the fixed marker, phone/note → ``NULL``; reference, times and status
kept), delete ``email_log`` 90 days after ``scheduled_time``, ``audit_log`` 12 months
after ``occurred_at``, and delete sent/failed ``outbox`` rows 90 days after
``created_at`` (pending kept).

``apply_rule`` runs one statement in its own committed transaction and returns the
affected-row count. The anonymise transform is defined once here and exposed through
``anonymise_appointments`` so the UC-007 privacy delete (S-023) reuses it and cannot
drift: both paths apply the appointments rule's ``set_columns`` and guard on
``customer_email <> "[removed]"``, which also makes a repeat run a no-op.

Only the repository imports SQLAlchemy (P-ADR-006 rule 4).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.repository import tables
from app.repository.db import engine

# X4: the fixed anonymisation marker — a reserved value that can never collide with a
# real customer email address.
REMOVED: str = "[removed]"


@dataclass(frozen=True)
class RetentionRule:
    """One retention line: what to measure and what to do past the cutoff.

    ``eligible_statuses`` limits a delete to those row states (empty = all rows);
    ``set_columns`` map an anonymise update's column → marker/``None``; ``guard_column``
    is the non-null marker column that makes the anonymise idempotent.
    """

    table: str
    kind: str
    date_column: str
    period: timedelta
    eligible_statuses: tuple[str, ...] = ()
    set_columns: Mapping[str, str | None] | None = None
    guard_column: str | None = None


RETENTION_RULES: tuple[RetentionRule, ...] = (
    RetentionRule(
        table="appointments",
        kind="anonymise",
        date_column="start_time",
        period=timedelta(days=365),
        set_columns={
            "customer_name": REMOVED,
            "customer_email": REMOVED,
            "customer_phone": None,
            "note": None,
        },
        guard_column="customer_email",
    ),
    RetentionRule(
        table="email_log",
        kind="delete",
        date_column="scheduled_time",
        period=timedelta(days=90),
    ),
    RetentionRule(
        table="audit_log",
        kind="delete",
        date_column="occurred_at",
        period=timedelta(days=365),
    ),
    RetentionRule(
        table="outbox",
        kind="delete",
        date_column="created_at",
        period=timedelta(days=90),
        eligible_statuses=("sent", "failed"),
    ),
)


def apply_rule(database_url: str, rule: RetentionRule, now: datetime) -> int:
    """Apply one retention rule in its own committed transaction; return affected rows.

    ``delete`` removes rows past the period (plus the status filter when set);
    ``anonymise`` updates rows past the period whose guard column is not yet the marker,
    so the bounded WHERE plus the guard make repeated runs idempotent.
    """
    table = tables.metadata.tables[rule.table]
    cutoff = now - rule.period
    date_col = table.c[rule.date_column]

    with engine(database_url).connect() as conn:
        with conn.begin():
            if rule.kind == "delete":
                conditions = [date_col < cutoff]
                if rule.eligible_statuses:
                    conditions.append(table.c.status.in_(rule.eligible_statuses))
                result = conn.execute(sa.delete(table).where(*conditions))
            elif rule.kind == "anonymise":
                assert rule.set_columns is not None
                assert rule.guard_column is not None
                result = conn.execute(
                    sa.update(table)
                    .where(date_col < cutoff, table.c[rule.guard_column] != REMOVED)
                    .values(**rule.set_columns)
                )
            else:
                raise ValueError(f"unknown retention kind: {rule.kind!r}")
            return result.rowcount


def anonymise_appointments_in(conn: Connection, *, references: Sequence[str]) -> int:
    """Anonymise the given references with the appointments rule's transform.

    The connection-taking form (S-023, S1): the ``set_columns`` and the
    ``customer_email <> "[removed]"`` guard come from the appointments retention rule, so
    this path and the 12-month job cannot drift. Runs inside the caller's transaction and
    returns the count of rows actually anonymised (a row already marked is left untouched
    and not counted).
    """
    rule = next(r for r in RETENTION_RULES if r.table == "appointments")
    assert rule.set_columns is not None
    assert rule.guard_column is not None

    table = tables.metadata.tables["appointments"]
    result = conn.execute(
        sa.update(table)
        .where(
            table.c.reference.in_(references),
            table.c[rule.guard_column] != REMOVED,
        )
        .values(**rule.set_columns)
    )
    return result.rowcount


def anonymise_appointments(database_url: str, *, references: Sequence[str]) -> int:
    """Anonymise exactly the given references in their own committed transaction.

    Shared with the UC-007 privacy delete (S-023): delegates to
    ``anonymise_appointments_in`` so the two paths share one transform, while keeping the
    existing self-transacting signature for S-021 callers and tests.
    """
    with engine(database_url).connect() as conn:
        with conn.begin():
            return anonymise_appointments_in(conn, references=references)
