"""Repository schema and Alembic migrations (S2).

Covers the six-table acceptance criterion ("persistence/*"): ``alembic upgrade head``
creates ``appointments``, ``email_log``, ``settings``, ``owner_account``,
``google_connection`` and ``audit_log`` with the columns and types of persistence.yaml;
INV-1 (the partial unique index on ``appointments.start_time WHERE status = 'Booked'``
and its behaviour); and X1 (the nullable ``trace_id`` columns on ``email_log`` and
``audit_log``).

The DB-backed tests share the session-scoped ``applied_migrations`` fixture in
``tests/conftest.py``, which runs ``alembic upgrade head`` once against ``DATABASE_URL``.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml
from sqlalchemy.exc import IntegrityError

from app.repository import tables

_ROOT = Path(__file__).resolve().parent.parent
_PERSISTENCE_YAML = _ROOT / "specs" / "architecture" / "persistence.yaml"

TABLES = [
    "appointments",
    "email_log",
    "settings",
    "owner_account",
    "google_connection",
    "audit_log",
]


def _persistence_tables() -> dict:
    return yaml.safe_load(_PERSISTENCE_YAML.read_text())["tables"]


def _type_kind(coltype: sa.types.TypeEngine) -> str:
    """Name a SQLAlchemy column type the same way persistence.yaml does.

    ``BigInteger`` is checked before ``Integer`` because it is a subclass of it, and a
    reflected ``BIGINT`` must read as ``bigint``, not ``integer``.
    """
    if isinstance(coltype, sa.Boolean):
        return "boolean"
    if isinstance(coltype, sa.DateTime):
        return "timestamptz" if getattr(coltype, "timezone", False) else "datetime"
    if isinstance(coltype, sa.BigInteger):
        return "bigint"
    if isinstance(coltype, sa.Integer):
        return "integer"
    if isinstance(coltype, sa.Text):
        return "text"
    return "unknown"


def _appointment_row(reference: str, start_time: datetime, *, status: str = "Booked") -> dict:
    """A complete, valid insertion row for an appointment (every required column)."""
    return {
        "reference": reference,
        "start_time": start_time,
        "end_time": start_time + timedelta(minutes=30),
        "status": status,
        "customer_name": "Test Customer",
        "customer_email": "test@example.com",
        "reminder_choice": "15_min",
        "reminder_status": "Pending",
        "created_at": start_time - timedelta(hours=3),
        "google_sync_status": "Pending",
        "flagged": False,
    }


def test_tables_metadata_matches_persistence_yaml():
    # Acceptance criterion: persistence/* (six tables) — columns and types mirror the spec.
    """No DB needed: the SQLAlchemy metadata mirrors persistence.yaml's columns/types."""
    spec = _persistence_tables()

    missing = set(TABLES) - set(tables.metadata.tables)
    assert not missing, f"metadata is missing tables: {sorted(missing)}"

    for table_name, table_spec in spec.items():
        table = tables.metadata.tables[table_name]
        assert set(table.c.keys()) == set(table_spec["columns"]), (
            f"{table_name} columns differ from persistence.yaml"
        )
        for column_name, column_spec in table_spec["columns"].items():
            column = table.c[column_name]
            assert _type_kind(column.type) == column_spec["type"], (
                f"{table_name}.{column_name} is {_type_kind(column.type)}, "
                f"persistence.yaml says {column_spec['type']}"
            )


def test_table_primary_keys_match_interface():
    """The repository exposes the primary keys the plan names (settings has none)."""
    assert list(tables.appointments.primary_key.columns.keys()) == ["reference"]
    assert _type_kind(tables.appointments.c.reference.type) == "text"

    assert list(tables.email_log.primary_key.columns.keys()) == ["id"]
    assert _type_kind(tables.email_log.c.id.type) == "bigint"

    assert list(tables.settings.primary_key.columns.keys()) == []

    assert list(tables.owner_account.primary_key.columns.keys()) == ["email"]
    assert _type_kind(tables.owner_account.c.email.type) == "text"

    assert list(tables.google_connection.primary_key.columns.keys()) == ["calendar_id"]
    assert _type_kind(tables.google_connection.c.calendar_id.type) == "text"

    assert list(tables.audit_log.primary_key.columns.keys()) == ["id"]
    assert _type_kind(tables.audit_log.c.id.type) == "bigint"


def test_upgrade_creates_six_tables_with_expected_columns(applied_migrations):
    # Acceptance criterion: persistence/* (six tables) — upgrade head creates them all.
    engine = sa.create_engine(applied_migrations)
    inspector = sa.inspect(engine)
    actual_tables = set(inspector.get_table_names())

    assert set(TABLES) <= actual_tables

    spec = _persistence_tables()
    for table_name, table_spec in spec.items():
        actual = {column["name"]: column for column in inspector.get_columns(table_name)}
        assert set(actual) == set(table_spec["columns"]), (
            f"{table_name} columns differ from persistence.yaml after upgrade"
        )
        for column_name, column_spec in table_spec["columns"].items():
            column = actual[column_name]
            assert _type_kind(column["type"]) == column_spec["type"], (
                f"{table_name}.{column_name} is {_type_kind(column['type'])}, "
                f"persistence.yaml says {column_spec['type']}"
            )


@pytest.mark.req("INV-1")
def test_partial_unique_index_exists(applied_migrations):
    engine = sa.create_engine(applied_migrations)
    indexes = sa.inspect(engine).get_indexes("appointments")

    matches = [index for index in indexes if index["name"] == "uq_appointments_start_time_booked"]
    assert len(matches) == 1, f"expected uq_appointments_start_time_booked, got {indexes}"

    index = matches[0]
    assert index["unique"] is True
    assert index["column_names"] == ["start_time"]

    where = index.get("dialect_options", {}).get("postgresql_where", "")
    assert "status" in where and "Booked" in where, (
        f"expected a partial index WHERE status = 'Booked', got {where!r}"
    )


@pytest.mark.req("INV-1")
def test_second_booked_at_same_start_time_rejected(applied_migrations):
    engine = sa.create_engine(applied_migrations)
    start_time = datetime(2026, 1, 15, 9, 0, tzinfo=UTC)

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(
                tables.appointments.insert().values(**_appointment_row("INV1-BOOKED-1", start_time))
            )
            with pytest.raises(IntegrityError):
                conn.execute(
                    tables.appointments.insert().values(
                        **_appointment_row("INV1-BOOKED-2", start_time)
                    )
                )
        finally:
            transaction.rollback()


@pytest.mark.req("INV-1")
def test_overlapping_booked_start_times_rejected(applied_migrations):
    # The partial unique index refuses only an identical start; the 0005 exclusion
    # constraint refuses any overlap between Booked rows (R-RULE-3/R-RULE-5), which is
    # what a 45/60-minute slot needs to stop 10:00 vs 10:30 double-booking.
    engine = sa.create_engine(applied_migrations)
    base = datetime(2026, 1, 20, 10, 0, tzinfo=UTC)

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(
                tables.appointments.insert().values(**_appointment_row("INV1-OVERLAP-1", base))
            )
            with pytest.raises(IntegrityError):
                conn.execute(
                    tables.appointments.insert().values(
                        **_appointment_row("INV1-OVERLAP-2", base + timedelta(minutes=15))
                    )
                )
        finally:
            transaction.rollback()


@pytest.mark.req("INV-1")
def test_back_to_back_booked_do_not_overlap(applied_migrations):
    # Half-open ranges: a booking ending exactly when the next starts is not an overlap.
    engine = sa.create_engine(applied_migrations)
    base = datetime(2026, 1, 20, 10, 0, tzinfo=UTC)

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(
                tables.appointments.insert().values(**_appointment_row("INV1-ADJ-1", base))
            )
            conn.execute(
                tables.appointments.insert().values(
                    **_appointment_row("INV1-ADJ-2", base + timedelta(minutes=30))
                )
            )
        finally:
            transaction.rollback()


@pytest.mark.req("INV-1")
def test_cancelled_then_booked_same_start_time_allowed(applied_migrations):
    engine = sa.create_engine(applied_migrations)
    start_time = datetime(2026, 2, 1, 14, 0, tzinfo=UTC)

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(
                tables.appointments.insert().values(
                    **_appointment_row("INV1-CANCELLED", start_time, status="Cancelled")
                )
            )
            conn.execute(
                tables.appointments.insert().values(**_appointment_row("INV1-BOOKED", start_time))
            )

            count = conn.execute(
                sa.select(sa.func.count())
                .select_from(tables.appointments)
                .where(tables.appointments.c.start_time == start_time)
            ).scalar_one()
            assert count == 2
        finally:
            transaction.rollback()


@pytest.mark.req("X1")
def test_trace_id_columns_present(applied_migrations):
    engine = sa.create_engine(applied_migrations)
    inspector = sa.inspect(engine)

    for table_name in ("email_log", "audit_log"):
        columns = {column["name"]: column for column in inspector.get_columns(table_name)}
        assert "trace_id" in columns, f"{table_name} has no trace_id column"
        assert columns["trace_id"]["nullable"] is True, f"{table_name}.trace_id should be nullable"
        assert _type_kind(columns["trace_id"]["type"]) == "text", (
            f"{table_name}.trace_id should be text"
        )
