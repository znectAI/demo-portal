"""BFF slot-list endpoint (S4) — ``GET /ui/api/slots``.

Covers the endpoint's wiring: a seeded settings row + an empty/filled busy cache produce a
``200`` whose body is the mapped view (EX-WEB-1's ``days`` / EX-WEB-5's ``noSlots``). The
endpoint reads ``now`` from the wall clock and busy times only from the 5-minute cache, so the
tests stamp ``busy_cache`` with ``datetime.now(UTC)`` and assert structure rather than exact
times. A missing settings row surfaces as the existing ``500`` problem+json (S-013 refines it).
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository import tables
from app.service.busy_cache import BusyInterval, busy_cache

_PHONE = "01234 567890"
_EMPTY_MESSAGE = "There are no free times in the next 30 days."


def _seed_settings(url: str, **overrides) -> None:
    row = {
        "business_timezone": "Europe/Amsterdam",
        "slot_length_minutes": 30,
        "business_phone": _PHONE,
        "business_address": "1 Main Street, Amsterdam",
        "owner_notification_email": "owner@example.com",
    }
    row.update(overrides)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))
            conn.execute(sa.insert(tables.settings).values(**row))


def _clear_settings(url: str) -> None:
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))


def _client(url: str) -> TestClient:
    return TestClient(create_app(Settings(database_url=url)), base_url="https://testserver")


@pytest.fixture(autouse=True)
def _clean_busy_cache():
    busy_cache.clear()
    yield
    busy_cache.clear()


@pytest.mark.req("EX-WEB-1")
def test_slots_returns_200_with_mapped_days(applied_migrations):
    _seed_settings(applied_migrations)
    # No busy cached → every half-hour is free, so ``days`` is never empty.
    with _client(applied_migrations) as client:
        response = client.get("/ui/api/slots")

    assert response.status_code == 200
    body = response.json()
    assert body["days"]
    assert "noSlots" not in body
    for day in body["days"]:
        assert set(day) == {"date", "times"}
        assert isinstance(day["date"], str)
        assert day["times"]
        assert all(re.fullmatch(r"\d{2}:\d{2}", time) for time in day["times"])


@pytest.mark.req("UC-001.AC11")
def test_slots_empty_returns_no_slots_view(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    busy_cache.put([BusyInterval(now - timedelta(days=1), now + timedelta(days=31))], now)

    with _client(applied_migrations) as client:
        response = client.get("/ui/api/slots")

    assert response.status_code == 200
    assert response.json() == {
        "days": [],
        "noSlots": {"message": _EMPTY_MESSAGE, "businessPhone": _PHONE},
    }


def test_slots_missing_settings_returns_500(applied_migrations):
    _clear_settings(applied_migrations)
    # The 500 handler sends the response then re-raises, so suppress the re-raise here.
    app = create_app(Settings(database_url=applied_migrations))
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as client:
        response = client.get("/ui/api/slots")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert set(response.json()) == {"traceId"}
