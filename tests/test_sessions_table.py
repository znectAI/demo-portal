"""Sessions table and its Alembic migration (S1).

Covers the S-007 platform-infrastructure schema (X3, P-ADR-009): ``alembic upgrade
head`` creates the ``sessions`` table with the columns the plan names — PK
``id_hash`` text (the SHA-256 of the opaque session id); ``account_email``/``role``/
``csrf_token`` text; ``created_at``/``last_seen_at`` timestamptz. Sessions are X3
platform infrastructure, not a canonical entity, so they are not in persistence.yaml.

The metadata check needs no database; the upgrade check shares the session-scoped
``applied_migrations`` fixture in ``tests/conftest.py``.
"""

import pytest
import sqlalchemy as sa

from app.repository import tables

SESSIONS_COLUMNS = {
    "id_hash": "text",
    "account_email": "text",
    "role": "text",
    "csrf_token": "text",
    "created_at": "timestamptz",
    "last_seen_at": "timestamptz",
}


def _type_kind(coltype: sa.types.TypeEngine) -> str:
    """Name a column type the same way the plan does (text / timestamptz)."""
    if isinstance(coltype, sa.DateTime):
        return "timestamptz" if getattr(coltype, "timezone", False) else "datetime"
    if isinstance(coltype, sa.BigInteger):
        return "bigint"
    if isinstance(coltype, sa.Integer):
        return "integer"
    if isinstance(coltype, sa.Text):
        return "text"
    return "unknown"


def test_sessions_table_metadata():
    """S1: the repository metadata declares the sessions table and its columns."""
    assert "sessions" in tables.metadata.tables, "repository metadata has no sessions table"
    table = tables.metadata.tables["sessions"]

    assert set(table.c.keys()) == set(SESSIONS_COLUMNS)
    for column_name, expected in SESSIONS_COLUMNS.items():
        column = table.c[column_name]
        assert _type_kind(column.type) == expected, (
            f"sessions.{column_name} is {_type_kind(column.type)}, the plan says {expected}"
        )

    # Primary key: the SHA-256 hex of the opaque session id.
    assert list(table.primary_key.columns.keys()) == ["id_hash"]
    assert _type_kind(table.c.id_hash.type) == "text"


@pytest.mark.req("X3")
def test_upgrade_creates_sessions_table(applied_migrations):
    """S1: ``alembic upgrade head`` creates sessions with the planned columns."""
    engine = sa.create_engine(applied_migrations)
    inspector = sa.inspect(engine)

    assert "sessions" in set(inspector.get_table_names())

    actual = {column["name"]: column for column in inspector.get_columns("sessions")}
    assert set(actual) == set(SESSIONS_COLUMNS)
    for column_name, expected in SESSIONS_COLUMNS.items():
        column = actual[column_name]
        assert _type_kind(column["type"]) == expected, (
            f"sessions.{column_name} is {_type_kind(column['type'])}, the plan says {expected}"
        )

    pk = inspector.get_pk_constraint("sessions")
    assert pk["constrained_columns"] == ["id_hash"]
