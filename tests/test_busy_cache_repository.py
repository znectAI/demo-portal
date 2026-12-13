"""Repository for the shared busy-time cache (S1, issue-90) — ``load``/``replace``/``clear``.

The owner's Google busy times live in a Postgres ``busy_cache`` table
(``id``, ``start_time``, ``end_time``, ``stamped_at``) so the scheduler process's poll and the
api process's slot list / Confirm fallback read the same data (ADR-004). S1 proves the table is
created by ``alembic upgrade head`` and that the repository's ``load``/``replace``/``clear``
round-trip intervals against the real database.

``load`` returns ``(stamped_at, spans)`` — ``stamped_at`` is ``None`` when the table is empty —
with spans as plain ``(start, end)`` pairs, not ``BusyInterval`` (the service owns the TTL and
the interval type). ``replace`` deletes every row and inserts the new spans under one stamp;
``clear`` removes every row.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.repository import busy_cache as repo
from app.repository import tables

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
SPAN_A = (
    datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
    datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
)
SPAN_B = (
    datetime(2026, 12, 2, 9, 0, tzinfo=UTC),
    datetime(2026, 12, 2, 10, 0, tzinfo=UTC),
)


def _type_kind(coltype: sa.types.TypeEngine) -> str:
    """Name a SQLAlchemy column type the same way persistence.yaml does."""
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


def _sorted_spans(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    return sorted(spans, key=lambda span: (span[0], span[1]))


def _load(url: str) -> tuple[datetime | None, list[tuple[datetime, datetime]]]:
    with sa.create_engine(url).connect() as conn:
        return repo.load(conn)


def _replace(
    url: str,
    spans: list[tuple[datetime, datetime]],
    stamped_at: datetime,
) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            repo.replace(conn, spans, stamped_at)


def _clear(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            repo.clear(conn)


@pytest.fixture(autouse=True)
def _clean_busy_cache(applied_migrations: str):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
    yield
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))


# --------------------------------------------------------------------------- table / migration


@pytest.mark.req("ADR-004")
def test_busy_cache_table_metadata_holds_only_start_end_stamp_and_id():
    table = tables.busy_cache
    assert set(table.c.keys()) == {"id", "start_time", "end_time", "stamped_at"}
    assert _type_kind(table.c.start_time.type) == "timestamptz"
    assert _type_kind(table.c.end_time.type) == "timestamptz"
    assert _type_kind(table.c.stamped_at.type) == "timestamptz"
    # The surrogate id is the primary key; nothing here carries event titles or ids.
    assert list(table.primary_key.columns.keys()) == ["id"]


@pytest.mark.req("ADR-004")
def test_upgrade_creates_busy_cache_table(applied_migrations):
    engine = sa.create_engine(applied_migrations)
    inspector = sa.inspect(engine)

    assert "busy_cache" in inspector.get_table_names()

    columns = {column["name"]: column for column in inspector.get_columns("busy_cache")}
    assert set(columns) == {"id", "start_time", "end_time", "stamped_at"}
    assert _type_kind(columns["start_time"]["type"]) == "timestamptz"
    assert _type_kind(columns["end_time"]["type"]) == "timestamptz"
    assert _type_kind(columns["stamped_at"]["type"]) == "timestamptz"


# --------------------------------------------------------------------------- load / replace / clear


def test_load_empty_returns_none_stamp_and_no_spans(applied_migrations):
    stamped_at, spans = _load(applied_migrations)

    assert stamped_at is None
    assert spans == []


def test_replace_then_load_roundtrips_spans_and_stamp(applied_migrations):
    _replace(applied_migrations, [SPAN_A, SPAN_B], NOW)

    stamped_at, spans = _load(applied_migrations)

    assert stamped_at.astimezone(UTC) == NOW
    assert _sorted_spans(spans) == _sorted_spans([SPAN_A, SPAN_B])


def test_replace_overwrites_previous_rows_and_stamp(applied_migrations):
    later = NOW + timedelta(minutes=1)
    _replace(applied_migrations, [SPAN_A], NOW)
    _replace(applied_migrations, [SPAN_B], later)

    stamped_at, spans = _load(applied_migrations)

    assert stamped_at.astimezone(UTC) == later
    assert _sorted_spans(spans) == _sorted_spans([SPAN_B])


def test_clear_removes_every_row(applied_migrations):
    _replace(applied_migrations, [SPAN_A, SPAN_B], NOW)
    _clear(applied_migrations)

    stamped_at, spans = _load(applied_migrations)

    assert stamped_at is None
    assert spans == []
