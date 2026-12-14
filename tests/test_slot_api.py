"""BFF slot-list endpoint (S4) — ``GET /ui/api/slots``.

Covers the endpoint's wiring: a seeded settings row + an empty/filled busy cache produce a
``200`` whose body is the mapped view (EX-WEB-22's ``days`` / EX-WEB-5's ``noSlots``), each
day carrying its business-local ``day`` (``YYYY-MM-DD``) beside the ``date`` label. The
endpoint reads ``now`` from the wall clock and busy times only from the 5-minute cache, so the
tests stamp ``busy_cache`` with ``datetime.now(UTC)`` and assert structure rather than exact
times. A missing settings row surfaces as the existing ``500`` problem+json (S-013 refines it).
"""

import re
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.repository import tables
from app.service.busy_cache import BusyInterval, BusyTimeCache

_PHONE = "01234 567890"
_EMPTY_MESSAGE = "There are no free times in the next 30 days."
_TIMEZONE = "Europe/Amsterdam"


def _day_is_local_date(day: dict) -> bool:
    """``day`` is the business-local date of the day's first slot's UTC start."""
    start = datetime.fromisoformat(day["slots"][0]["start"].replace("Z", "+00:00"))
    return day["day"] == start.astimezone(ZoneInfo(_TIMEZONE)).date().isoformat()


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
def _clean_busy_cache(applied_migrations):
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))
    yield
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.busy_cache))


@pytest.mark.req("UC-001.AC1", "EX-WEB-22")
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
        assert set(day) == {"day", "date", "times", "slots"}
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", day["day"])
        assert isinstance(day["date"], str)
        assert day["times"]
        assert all(re.fullmatch(r"\d{2}:\d{2}", time) for time in day["times"])
        # ``slots`` mirrors ``times`` by index (P1 hands ``slots[i]`` to the ``times[i]``
        # button), each an ISO/Z UTC instant pair.
        assert len(day["slots"]) == len(day["times"])
        for slot in day["slots"]:
            assert set(slot) == {"start", "end"}
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", slot["start"])
            assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", slot["end"])


@pytest.mark.req("UC-001.AC10")
def test_slots_days_are_local_dates_within_thirty_day_window(applied_migrations):
    _seed_settings(applied_migrations)
    with _client(applied_migrations) as client:
        body = client.get("/ui/api/slots").json()

    assert body["days"]
    # EX-WEB-22: assert the new ``day`` key's presence first, so an unbuilt mapping fails
    # on this assertion rather than a KeyError from the reads below.
    assert all("day" in day for day in body["days"]), "slot-list days must carry `day` (EX-WEB-22)"
    day_dates = [date.fromisoformat(day["day"]) for day in body["days"]]
    # ``day`` is the true business-local date of each offered day, never the UTC date.
    for day in body["days"]:
        assert _day_is_local_date(day)
    # The 30-day window is unchanged: no offered day is more than 30 days after the first
    # (the exact last-day == today+30 and no-day-31 are pinned in `test_slot_list.py`).
    assert max(day_dates) - min(day_dates) <= timedelta(days=30)


@pytest.mark.req("UC-001.AC11")
def test_slots_empty_returns_no_slots_view(applied_migrations):
    _seed_settings(applied_migrations)
    now = datetime.now(UTC)
    BusyTimeCache(applied_migrations).put(
        [BusyInterval(now - timedelta(days=1), now + timedelta(days=31))], now
    )

    with _client(applied_migrations) as client:
        response = client.get("/ui/api/slots")

    assert response.status_code == 200
    assert response.json() == {
        "days": [],
        "noSlots": {"message": _EMPTY_MESSAGE, "businessPhone": _PHONE},
    }


@pytest.mark.req("UC-001.AC4")
def test_slots_filters_owner_busy_times_written_by_another_instance(applied_migrations):
    _seed_settings(applied_migrations)

    with _client(applied_migrations) as client:
        offered_before = {
            slot["start"]
            for day in client.get("/ui/api/slots").json()["days"]
            for slot in day["slots"]
        }
    assert offered_before
    target = sorted(offered_before)[1]  # an offered half-hour slot, kept away from the window edge

    start = datetime.fromisoformat(target.replace("Z", "+00:00"))
    now = datetime.now(UTC)
    # The scheduler process wrote the owner's busy span through its own cache instance.
    BusyTimeCache(applied_migrations).put([BusyInterval(start, start + timedelta(minutes=30))], now)

    with _client(applied_migrations) as client:
        offered_after_body = client.get("/ui/api/slots").json()

    offered_after = {slot["start"] for day in offered_after_body["days"] for slot in day["slots"]}

    # The overlapping slot drops; the rest of the grid is still offered.
    assert target not in offered_after
    assert offered_after == offered_before - {target}

    # The added `day` field survives the busy filter: each remaining day still carries the
    # true business-local date of its first slot (the filter only removes slots). Assert its
    # presence before `_day_is_local_date` reads it, so the unbuilt mapping's red failure is
    # an assertion, not a KeyError inside the helper.
    assert all("day" in day for day in offered_after_body["days"]), (
        "slot-list days must carry `day` (EX-WEB-22)"
    )
    for day in offered_after_body["days"]:
        assert _day_is_local_date(day)


def test_slots_missing_settings_returns_500(applied_migrations):
    _clear_settings(applied_migrations)
    # The 500 handler sends the response then re-raises, so suppress the re-raise here.
    app = create_app(Settings(database_url=applied_migrations))
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as client:
        response = client.get("/ui/api/slots")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert set(response.json()) == {"traceId"}


# ------------------------------------------------------------------- GET /ui/api/booking-form

_START = "2026-12-01T08:00:00Z"
_END = "2026-12-01T08:30:00Z"

_BOOKING_FORM_REMINDER_OPTIONS = [
    {"value": "15_min", "label": "15 minutes before", "default": True},
    {"value": "1_hour", "label": "1 hour before", "default": False},
    {"value": "24_hours", "label": "24 hours before", "default": False},
    {"value": "none", "label": "No reminder", "default": False},
]


@pytest.mark.req("EX-WEB-7")
def test_booking_form_returns_200_with_form_view(applied_migrations):
    _seed_settings(applied_migrations)

    with _client(applied_migrations) as client:
        response = client.get("/ui/api/booking-form", params={"start": _START, "end": _END})

    assert response.status_code == 200
    # Amsterdam is UTC+1 in December: 08:00Z renders as 09:00 local on Tuesday 1 December.
    assert response.json() == {
        "slot": "2026-12-01T08:00:00Z",
        "slotLabel": "Tuesday 1 December, 09:00",
        "noteMaxLength": 500,
        "reminderOptions": _BOOKING_FORM_REMINDER_OPTIONS,
        "privacyNoticeUrl": "/privacy",
    }


@pytest.mark.req("EX-WEB-7")
def test_booking_form_accepts_plus_00_00_offset(applied_migrations):
    _seed_settings(applied_migrations)

    with _client(applied_migrations) as client:
        response = client.get(
            "/ui/api/booking-form",
            params={"start": "2026-12-01T08:00:00+00:00", "end": "2026-12-01T08:30:00+00:00"},
        )

    assert response.status_code == 200
    assert response.json()["slot"] == "2026-12-01T08:00:00Z"


@pytest.mark.parametrize(
    "params",
    [
        {},  # both missing
        {"start": _START},  # end missing
        {"end": _END},  # start missing
        {"start": "2026-12-01", "end": _END},  # start is a date, not an instant
        {"start": _START, "end": "2026-12-01"},  # end is a date, not an instant
        {"start": "not-a-time", "end": _END},  # start garbage
        {"start": _START, "end": "not-a-time"},  # end garbage
        {"start": "2026-12-01T08:00:00+01:00", "end": _END},  # start has a non-UTC offset
    ],
    ids=[
        "missing-both",
        "missing-end",
        "missing-start",
        "start-date-only",
        "end-date-only",
        "start-garbage",
        "end-garbage",
        "start-non-utc-offset",
    ],
)
def test_booking_form_invalid_start_end_returns_422(applied_migrations, params):
    _seed_settings(applied_migrations)

    with _client(applied_migrations) as client:
        response = client.get("/ui/api/booking-form", params=params)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")


def test_booking_form_missing_settings_returns_500(applied_migrations):
    _clear_settings(applied_migrations)
    app = create_app(Settings(database_url=applied_migrations))
    with TestClient(app, base_url="https://testserver", raise_server_exceptions=False) as client:
        response = client.get("/ui/api/booking-form", params={"start": _START, "end": _END})

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert set(response.json()) == {"traceId"}
