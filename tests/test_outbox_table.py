"""Outbox table and its Alembic migration (S1).

Covers the S-004 platform-infrastructure schema (P-ADR-004, NFR-10): ``alembic
upgrade head`` creates the ``outbox`` table with the columns the plan names — PK
``id`` bigint identity; ``channel``/``idempotency_key``/``status``/``trace_id``
text; ``attempts``/``max_attempts``/``base_delay_seconds``/``cap_delay_seconds``
integer; ``payload`` jsonb; ``next_attempt_at``/``created_at`` timestamptz;
``sent_at`` timestamptz null; ``last_error`` text null — and the index
``ix_outbox_status_next_attempt_at`` on ``(status, next_attempt_at)``.

The metadata check needs no database; the upgrade checks share the session-scoped
``applied_migrations`` fixture in ``tests/conftest.py``.
"""

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from app.repository import tables

OUTBOX_COLUMNS = {
    "id": "bigint",
    "channel": "text",
    "idempotency_key": "text",
    "status": "text",
    "trace_id": "text",
    "attempts": "integer",
    "max_attempts": "integer",
    "base_delay_seconds": "integer",
    "cap_delay_seconds": "integer",
    "payload": "jsonb",
    "next_attempt_at": "timestamptz",
    "created_at": "timestamptz",
    "sent_at": "timestamptz",
    "last_error": "text",
}

# Only sent_at and last_error are nullable; every other column is required.
NULLABLE_COLUMNS = {"sent_at", "last_error"}

INDEX_NAME = "ix_outbox_status_next_attempt_at"


def _type_kind(coltype: sa.types.TypeEngine) -> str:
    """Name a column type the same way the plan does (jsonb / bigint / …)."""
    if isinstance(coltype, sa.Boolean):
        return "boolean"
    if isinstance(coltype, sa.DateTime):
        return "timestamptz" if getattr(coltype, "timezone", False) else "datetime"
    if isinstance(coltype, sa.BigInteger):
        return "bigint"
    if isinstance(coltype, sa.Integer):
        return "integer"
    if isinstance(coltype, JSONB):
        return "jsonb"
    if isinstance(coltype, sa.Text):
        return "text"
    return "unknown"


def test_outbox_table_metadata():
    """S1: the repository metadata declares the outbox table, columns and index."""
    assert "outbox" in tables.metadata.tables, "repository metadata has no outbox table"
    table = tables.metadata.tables["outbox"]

    assert set(table.c.keys()) == set(OUTBOX_COLUMNS)
    for column_name, expected in OUTBOX_COLUMNS.items():
        column = table.c[column_name]
        assert _type_kind(column.type) == expected, (
            f"outbox.{column_name} is {_type_kind(column.type)}, the plan says {expected}"
        )
        assert column.nullable == (column_name in NULLABLE_COLUMNS), (
            f"outbox.{column_name} nullability doesn't match the plan"
        )

    # Primary key: id (bigint identity).
    assert list(table.primary_key.columns.keys()) == ["id"]
    assert _type_kind(table.c.id.type) == "bigint"

    # The (status, next_attempt_at) index the retry job's due-row lookup relies on.
    indexes = {index.name: index for index in table.indexes}
    assert INDEX_NAME in indexes, f"metadata lacks index {INDEX_NAME}"
    assert [column.name for column in indexes[INDEX_NAME].columns] == [
        "status",
        "next_attempt_at",
    ]


@pytest.mark.req("NFR-10")
def test_outbox_table_exists_with_index(applied_migrations):
    """AC8: ``alembic upgrade head`` creates outbox with the planned columns+index."""
    engine = sa.create_engine(applied_migrations)
    inspector = sa.inspect(engine)

    actual_tables = set(inspector.get_table_names())
    assert "outbox" in actual_tables

    actual = {column["name"]: column for column in inspector.get_columns("outbox")}
    assert set(actual) == set(OUTBOX_COLUMNS)
    for column_name, expected in OUTBOX_COLUMNS.items():
        column = actual[column_name]
        assert _type_kind(column["type"]) == expected, (
            f"outbox.{column_name} is {_type_kind(column['type'])}, the plan says {expected}"
        )
        assert column["nullable"] == (column_name in NULLABLE_COLUMNS), (
            f"outbox.{column_name} nullability doesn't match the plan"
        )

    indexes = {index["name"]: index for index in inspector.get_indexes("outbox")}
    assert INDEX_NAME in indexes, f"upgrade head lacks index {INDEX_NAME}"
    index = indexes[INDEX_NAME]
    assert index["unique"] is False
    assert index["column_names"] == ["status", "next_attempt_at"]
