"""Audit-log write path (X2): one row per attributable owner action.

``record`` takes the service's open transaction and fills ``occurred_at`` (now, UTC) and
``trace_id`` (from ``observability.current_trace_id()``) itself; the caller supplies only
the actor, the fixed ``event_type`` and an optional ``detail``. The table is append-only
(X2), so there is deliberately no update or delete here. Only the repository imports
SQLAlchemy (P-ADR-006 rule 4).
"""

from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.engine import Connection

from app.canonical.enums import AuditEventType
from app.observability import current_trace_id
from app.repository import tables


def record(
    conn: Connection,
    *,
    actor_email: str,
    event_type: AuditEventType,
    detail: str | None = None,
) -> None:
    """Write one audit row into the caller's open transaction."""
    conn.execute(
        sa.insert(tables.audit_log).values(
            occurred_at=datetime.now(UTC),
            actor_email=actor_email,
            event_type=event_type.value,
            detail=detail,
            trace_id=current_trace_id(),
        )
    )
