"""Google connection repository write path (S2).

Covers ``app/repository/google_connection.upsert_google_connection``: it inserts one
``google_connection`` row on the first write and, on a ``calendar_id`` primary-key conflict,
updates ``oauth_refresh_token``/``connection_status`` in place so a reconnect never creates
a second row (AC2). The repository round-trips the opaque token the service hands it
unchanged, so these tests use neutral placeholders rather than credentials.
"""

import pytest
import sqlalchemy as sa

from app.canonical.enums import GoogleConnectionStatus
from app.repository import db, tables
from app.repository import google_connection as google_connection_repo
from app.repository.google_connection import upsert_google_connection

# Neutral placeholders: the repository stores whatever opaque (already-encrypted) value the
# service gives it, so these are arbitrary strings, never credentials.
_STORED_OAUTH_A = "oauth-value-a"
_STORED_OAUTH_B = "oauth-value-b"


@pytest.fixture(autouse=True)
def _empty_google_connection(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.google_connection))
    yield


def _rows(url: str) -> list[dict]:
    with sa.create_engine(url).connect() as conn:
        stmt = sa.select(tables.google_connection).order_by(tables.google_connection.c.calendar_id)
        return [dict(row) for row in conn.execute(stmt).mappings()]


@pytest.mark.req("ADR-001")
def test_upsert_inserts_a_new_connection_row(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token=_STORED_OAUTH_A,
            connection_status=GoogleConnectionStatus.CONNECTED,
        )

    assert _rows(applied_migrations) == [
        {
            "calendar_id": "primary",
            "oauth_refresh_token": _STORED_OAUTH_A,
            "connection_status": "connected",
        }
    ]


@pytest.mark.req("ADR-001")
def test_upsert_replaces_on_conflict_leaving_one_row(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token=_STORED_OAUTH_A,
            connection_status=GoogleConnectionStatus.CONNECTED,
        )
    with db.transaction(applied_migrations) as conn:
        upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token=_STORED_OAUTH_B,
            connection_status=GoogleConnectionStatus.REVOKED,
        )

    rows = _rows(applied_migrations)
    assert len(rows) == 1
    assert rows[0]["oauth_refresh_token"] == _STORED_OAUTH_B
    assert rows[0]["connection_status"] == "revoked"


# ----------------------------------------------------------- set_status_if_connected (S-025 S1)


@pytest.mark.req("P3")
def test_set_status_if_connected_transitions_connected_row(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token=_STORED_OAUTH_A,
            connection_status=GoogleConnectionStatus.CONNECTED,
        )

    with db.transaction(applied_migrations) as conn:
        changed = google_connection_repo.set_status_if_connected(
            conn, status=GoogleConnectionStatus.REVOKED
        )

    assert changed is True
    assert _rows(applied_migrations)[0]["connection_status"] == "revoked"


@pytest.mark.req("P3")
@pytest.mark.parametrize(
    "status", [GoogleConnectionStatus.REVOKED, GoogleConnectionStatus.EXPIRED]
)
def test_set_status_if_connected_noop_when_not_connected(applied_migrations, status):
    with db.transaction(applied_migrations) as conn:
        upsert_google_connection(
            conn,
            calendar_id="primary",
            oauth_refresh_token=_STORED_OAUTH_A,
            connection_status=status,
        )

    with db.transaction(applied_migrations) as conn:
        changed = google_connection_repo.set_status_if_connected(
            conn, status=GoogleConnectionStatus.REVOKED
        )

    assert changed is False
    assert _rows(applied_migrations)[0]["connection_status"] == status.value


def test_set_status_if_connected_noop_when_no_row(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        changed = google_connection_repo.set_status_if_connected(
            conn, status=GoogleConnectionStatus.REVOKED
        )

    assert changed is False
    assert _rows(applied_migrations) == []
