"""Tests for the health endpoints — NFR-7 (the deployment/uptime probe target).

``GET /health/live`` answers ``200 {"status": "ok"}`` while the process is up and
never touches the database; ``GET /health/ready`` answers ``200 {"status": "ok"}``
when Postgres answers ``SELECT 1``, else ``503`` problem+json with only
``status``/``title``/``traceId``.
"""

import re
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository.jobs import write_heartbeat

HEX32 = re.compile(r"^[0-9a-f]{32}$")

REACHABLE = "postgresql+psycopg://postgres@localhost:5432/app_test"
UNREACHABLE = "postgresql+psycopg://postgres@127.0.0.1:1/app_test"


def _client(database_url: str) -> TestClient:
    return TestClient(create_app(Settings(database_url=database_url)))


@pytest.mark.req("NFR-7")
def test_live_ok():
    with _client(REACHABLE) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.req("NFR-7")
def test_live_never_touches_database():
    # ``/health/live`` must answer while the process is up, even with no database.
    with _client(UNREACHABLE) as client:
        response = client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.req("NFR-7")
def test_ready_ok():
    write_heartbeat(REACHABLE, datetime.now(UTC))
    with _client(REACHABLE) as client:
        response = client.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.req("NFR-7")
def test_ready_unavailable():
    with _client(UNREACHABLE) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")

    body = response.json()
    # No secrets, versions, or internals — exactly these three fields.
    assert set(body) == {"status", "title", "traceId"}
    assert body["status"] == 503
    assert body["title"] == "not ready"
    assert HEX32.fullmatch(body["traceId"])
    assert "postgres" not in response.text.lower()
    assert "DATABASE_URL" not in response.text
