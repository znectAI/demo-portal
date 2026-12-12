"""Tests for the readiness chain (X1 / NFR-7): repository → service → api.

Proves ``repository.db.ping`` and ``service.health.is_ready`` against the live
Postgres (and ``False`` on an unreachable URL), and that the health router
returns the documented 200/503 shapes — no secrets, versions or internals.
"""

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.health import create_health_router
from app.config import Settings
from app.repository import db
from app.repository.jobs import write_heartbeat
from app.service.health import is_ready

REACHABLE = "postgresql+psycopg://postgres@localhost:5432/app_test"
UNREACHABLE = "postgresql+psycopg://postgres@127.0.0.1:1/app_test"


def _app(database_url: str) -> FastAPI:
    app = FastAPI()
    app.include_router(create_health_router(Settings(database_url=database_url)))
    return app


@pytest.mark.req("NFR-7")
def test_ping_against_live_postgres():
    assert db.ping(REACHABLE) is True


@pytest.mark.req("NFR-7")
def test_ping_reports_false_on_unreachable_url():
    assert db.ping(UNREACHABLE) is False


@pytest.mark.req("NFR-7")
def test_is_ready_requires_ping_and_fresh_heartbeat():
    write_heartbeat(REACHABLE, datetime.now(UTC))
    assert is_ready(REACHABLE) is True
    assert is_ready(UNREACHABLE) is False


@pytest.mark.req("NFR-7")
def test_health_router_live_and_ready_shapes():
    write_heartbeat(REACHABLE, datetime.now(UTC))
    with TestClient(_app(REACHABLE)) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "ok"}
    assert ready.status_code == 200
    assert ready.json() == {"status": "ok"}


@pytest.mark.req("NFR-7")
def test_health_router_unavailable_shape():
    with TestClient(_app(UNREACHABLE)) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    # ``/health/live`` never touches the database, so it still answers.
    assert live.status_code == 200
    assert live.json() == {"status": "ok"}

    assert ready.status_code == 503
    assert ready.headers["content-type"].startswith("application/problem+json")

    body = ready.json()
    # No secrets, versions, or internals — exactly these three fields.
    assert set(body) == {"status", "title", "traceId"}
    assert body["status"] == 503
    assert body["title"] == "not ready"
    assert "postgres" not in ready.text.lower()
    assert "DATABASE_URL" not in ready.text
