"""BFF privacy-notice endpoint (S-022) — ``GET /ui/api/privacy``.

Covers UC-007.AC1's backend half: the endpoint is anonymous (no ``require_role``, no
CSRF/session cookie) and returns ``200`` with EX-WEB-12's view model built from the seeded
S-003 settings row — ``{"contact": {"phone": ..., "address": ...}, "retentionMonths": 12}``.
A missing settings row surfaces as the existing ``500`` problem+json (``{"traceId": ...}``),
the same shape ``/slots`` and ``/booking-form`` already return.
"""

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository import tables

_PHONE = "020 7946 0958"
_ADDRESS = "1 High Street, London SW1A 1AA"


def _seed_settings(url: str, **overrides) -> None:
    row = {
        "business_timezone": "Europe/London",
        "slot_length_minutes": 30,
        "business_phone": _PHONE,
        "business_address": _ADDRESS,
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


@pytest.mark.req("UC-007.AC1")
def test_privacy_returns_200_anonymously_with_contact_and_retention(applied_migrations):
    # No auth/session headers or CSRF token: the notice is a public, anonymous surface.
    _seed_settings(applied_migrations)

    with _client(applied_migrations) as client:
        response = client.get("/ui/api/privacy")

    assert response.status_code == 200
    # The phone/address come from the seeded S-003 settings row; retention is the fixed
    # 12-month constant, not read from the database.
    assert response.json() == {
        "contact": {"phone": _PHONE, "address": _ADDRESS},
        "retentionMonths": 12,
    }


@pytest.mark.req("UC-007.AC1")
def test_privacy_returns_settings_values_not_hardcoded(applied_migrations):
    # Pin that the endpoint maps the *settings row's* values, not placeholder constants.
    _seed_settings(
        applied_migrations,
        business_phone="0113 496 0000",
        business_address="2 Bridge Street, Leeds",
    )

    with _client(applied_migrations) as client:
        response = client.get("/ui/api/privacy")

    assert response.status_code == 200
    assert response.json() == {
        "contact": {"phone": "0113 496 0000", "address": "2 Bridge Street, Leeds"},
        "retentionMonths": 12,
    }


@pytest.mark.req("UC-007.AC1")
def test_privacy_missing_settings_returns_500_problem_json(applied_migrations):
    _clear_settings(applied_migrations)
    # The 500 handler sends the response then re-raises, so suppress the re-raise here.
    app = create_app(Settings(database_url=applied_migrations))
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as client:
        response = client.get("/ui/api/privacy")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert set(response.json()) == {"traceId"}
