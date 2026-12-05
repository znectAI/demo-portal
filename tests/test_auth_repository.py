"""Repository write path for owner auth (S1).

Covers the S1 interfaces: ``db.transaction`` (commit on success, rollback on error),
``owners.load_account``/``insert_account``/``update_login_failure``,
``sessions.SessionRow``/``create_session``/``load_session``/``touch_session`` and
``audit.record`` (``occurred_at`` = now UTC, ``trace_id`` from ``current_trace_id()``).

DB-backed tests share the session-scoped ``applied_migrations`` fixture.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa

from app.canonical import AuditEventType, OwnerAccount
from app.observability import new_trace
from app.repository import audit, db, owners, sessions, tables

NOW = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

TRACE_ID = "0af7651916cd43dd8448eb211c80319c"  # pragma: allowlist secret

# Placeholders, not credentials (kept out of keyword-named literals for detect-secrets).
_STORED_HASH = "x" * 16
_STORED_TOTP = "y" * 16
_PLACEHOLDER_CSRF = "c" * 32


@pytest.fixture(autouse=True)
def _empty_auth_tables(clean_auth_tables):
    yield


def _account(email: str = "owner@example.com", **overrides) -> OwnerAccount:
    values = {
        "email": email,
        "password_hash": _STORED_HASH,
        "totp_secret": _STORED_TOTP,
        "failed_login_count": 0,
        "locked_until": None,
    }
    values.update(overrides)
    return OwnerAccount(**values)


def _session_row(id_hash: str = "a" * 64, **overrides) -> sessions.SessionRow:
    values = {
        "id_hash": id_hash,
        "account_email": "owner@example.com",
        "role": "owner",
        "csrf_token": _PLACEHOLDER_CSRF,
        "created_at": NOW,
        "last_seen_at": NOW,
    }
    values.update(overrides)
    return sessions.SessionRow(**values)


def _load_raw(url: str, table, **where) -> dict:
    with sa.create_engine(url).connect() as conn:
        return dict(
            conn.execute(sa.select(table).where(*[table.c[k] == v for k, v in where.items()]))
            .mappings()
            .one()
        )


def test_transaction_commits_on_success(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        owners.insert_account(conn, _account())
    with sa.create_engine(applied_migrations).connect() as conn:
        assert owners.load_account(conn, "owner@example.com") is not None


def test_transaction_rolls_back_on_error(applied_migrations):
    with pytest.raises(RuntimeError):
        with db.transaction(applied_migrations) as conn:
            owners.insert_account(conn, _account())
            raise RuntimeError("boom")
    with sa.create_engine(applied_migrations).connect() as conn:
        assert owners.load_account(conn, "owner@example.com") is None


def test_owner_insert_and_load_round_trips(applied_migrations):
    account = _account(failed_login_count=2, locked_until=NOW)
    with db.transaction(applied_migrations) as conn:
        owners.insert_account(conn, account)

    with sa.create_engine(applied_migrations).connect() as conn:
        loaded = owners.load_account(conn, "owner@example.com")
    assert loaded == account


def test_load_account_unknown_returns_none(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        assert owners.load_account(conn, "nobody@example.com") is None


def test_update_login_failure_sets_count_and_locked_until(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        owners.insert_account(conn, _account())

    locked_until = NOW + timedelta(minutes=15)
    with db.transaction(applied_migrations) as conn:
        owners.update_login_failure(
            conn, "owner@example.com", failed_login_count=5, locked_until=locked_until
        )

    with sa.create_engine(applied_migrations).connect() as conn:
        loaded = owners.load_account(conn, "owner@example.com")
    assert loaded.failed_login_count == 5
    assert loaded.locked_until == locked_until


def test_update_login_failure_clears_lock(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        owners.insert_account(conn, _account(failed_login_count=5, locked_until=NOW))

    with db.transaction(applied_migrations) as conn:
        owners.update_login_failure(
            conn, "owner@example.com", failed_login_count=0, locked_until=None
        )

    with sa.create_engine(applied_migrations).connect() as conn:
        loaded = owners.load_account(conn, "owner@example.com")
    assert loaded.failed_login_count == 0
    assert loaded.locked_until is None


def test_session_row_fields():
    row = _session_row()
    assert row.id_hash == "a" * 64
    assert row.account_email == "owner@example.com"
    assert row.role == "owner"
    assert row.csrf_token == _PLACEHOLDER_CSRF
    assert row.created_at == NOW
    assert row.last_seen_at == NOW


def test_session_create_and_load_round_trips(applied_migrations):
    row = _session_row()
    with db.transaction(applied_migrations) as conn:
        sessions.create_session(conn, row)

    with sa.create_engine(applied_migrations).connect() as conn:
        loaded = sessions.load_session(conn, "a" * 64)
    assert loaded is not None
    assert loaded.account_email == "owner@example.com"
    assert loaded.role == "owner"
    assert loaded.csrf_token == _PLACEHOLDER_CSRF
    assert loaded.created_at == NOW
    assert loaded.last_seen_at == NOW


def test_load_session_unknown_returns_none(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        assert sessions.load_session(conn, "f" * 64) is None


def test_touch_session_updates_last_seen(applied_migrations):
    with db.transaction(applied_migrations) as conn:
        sessions.create_session(conn, _session_row())

    new_last_seen = NOW + timedelta(hours=2)
    with db.transaction(applied_migrations) as conn:
        sessions.touch_session(conn, "a" * 64, new_last_seen)

    with sa.create_engine(applied_migrations).connect() as conn:
        loaded = sessions.load_session(conn, "a" * 64)
    assert loaded.last_seen_at == new_last_seen


def test_audit_record_fills_occurred_at_and_trace_id(applied_migrations):
    new_trace(TRACE_ID)
    before = datetime.now(UTC)
    with db.transaction(applied_migrations) as conn:
        audit.record(
            conn,
            actor_email="owner@example.com",
            event_type=AuditEventType.LOGIN,
            detail="TOTP accepted",
        )
    after = datetime.now(UTC)

    row = _load_raw(applied_migrations, tables.audit_log, actor_email="owner@example.com")
    assert row["event_type"] == "login"
    assert row["detail"] == "TOTP accepted"
    assert before <= row["occurred_at"] <= after
    assert row["trace_id"] == TRACE_ID


def test_audit_record_detail_defaults_to_null(applied_migrations):
    new_trace(TRACE_ID)
    with db.transaction(applied_migrations) as conn:
        audit.record(conn, actor_email="owner@example.com", event_type=AuditEventType.LOGIN)

    row = _load_raw(applied_migrations, tables.audit_log, actor_email="owner@example.com")
    assert row["detail"] is None
