"""Scheduler heartbeat and readiness (S1, issue-79).

Covers ``app.repository.jobs.write_heartbeat`` / ``read_heartbeat`` (the single
``scheduler_heartbeat`` ``id = 1`` row upsert) and ``app.service.health.is_ready``
(X1 / NFR-7): a fresh beat plus a reachable Postgres is ready; a stale/absent beat
or an unreachable database is not; ``/health/ready`` answers the documented 200/503.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository.jobs import read_heartbeat, write_heartbeat
from app.service.health import is_ready

HEX32 = re.compile(r"^[0-9a-f]{32}$")

REACHABLE = "postgresql+psycopg://postgres@localhost:5432/app_test"
UNREACHABLE = "postgresql+psycopg://postgres@127.0.0.1:1/app_test"


@pytest.fixture
def _clean_heartbeat(applied_migrations):
    """Empty the single-row heartbeat table before each test."""
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.text("DELETE FROM scheduler_heartbeat"))
    yield


def _client(database_url: str) -> TestClient:
    return TestClient(create_app(Settings(database_url=database_url)))


@pytest.mark.req("X1")
@pytest.mark.req("NFR-7")
def test_ac3_heartbeat_round_trip(applied_migrations, _clean_heartbeat):
    now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)

    write_heartbeat(applied_migrations, now)

    assert read_heartbeat(applied_migrations) == now


@pytest.mark.req("X1")
@pytest.mark.req("NFR-7")
def test_ac3_heartbeat_none_before_first_beat(applied_migrations, _clean_heartbeat):
    assert read_heartbeat(applied_migrations) is None


@pytest.mark.req("X1")
def test_ac3_heartbeat_upserts_single_row(applied_migrations, _clean_heartbeat):
    first = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    later = first + timedelta(seconds=30)

    write_heartbeat(applied_migrations, first)
    write_heartbeat(applied_migrations, later)

    assert read_heartbeat(applied_migrations) == later
    with sa.create_engine(applied_migrations).connect() as conn:
        count = conn.execute(
            sa.text("SELECT count(*) FROM scheduler_heartbeat")
        ).scalar_one()
    assert count == 1


@pytest.mark.req("NFR-7")
def test_ac3_is_ready_true_with_fresh_beat(applied_migrations, _clean_heartbeat):
    write_heartbeat(applied_migrations, datetime.now(UTC))

    assert is_ready(REACHABLE) is True


@pytest.mark.req("NFR-7")
def test_ac3_is_ready_false_with_stale_beat(applied_migrations, _clean_heartbeat):
    write_heartbeat(applied_migrations, datetime.now(UTC) - timedelta(seconds=120))

    assert is_ready(REACHABLE) is False


@pytest.mark.req("NFR-7")
def test_ac3_is_ready_false_with_missing_beat(applied_migrations, _clean_heartbeat):
    assert is_ready(REACHABLE) is False


@pytest.mark.req("NFR-7")
def test_ac3_is_ready_false_when_database_unreachable(applied_migrations, _clean_heartbeat):
    write_heartbeat(applied_migrations, datetime.now(UTC))

    assert is_ready(UNREACHABLE) is False


@pytest.mark.req("NFR-7")
def test_ac3_health_ready_200_with_fresh_beat(applied_migrations, _clean_heartbeat):
    write_heartbeat(applied_migrations, datetime.now(UTC))

    with _client(REACHABLE) as client:
        response = client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.req("NFR-7")
def test_ac3_health_ready_503_shape_without_fresh_beat(applied_migrations, _clean_heartbeat):
    # A reachable database but no fresh heartbeat is still "not ready".
    with _client(REACHABLE) as client:
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")

    body = response.json()
    assert set(body) == {"status", "title", "traceId"}
    assert body["status"] == 503
    assert body["title"] == "not ready"
    assert HEX32.fullmatch(body["traceId"])
    assert "postgres" not in response.text.lower()
    assert "DATABASE_URL" not in response.text