"""Load-test scenario (S-020, step S1) — report, checks, pre-flight and drivers.

These tests pin the ``app.loadtest.scenario`` contract from ``docs/plans/issue-51.md``
before the code exists: the ``percentile`` nearest-rank helper, the ``LoadTestReport``
derived NFR-2/NFR-3 checks, ``render_report`` always ending in the indicative-only
``CAVEAT``, ``ensure_empty_database`` refusing a database that already holds an
appointment or a Google connection, and the two scenario drivers (the local run with
Google and email faked at the boundary, and the HTTP run against a stubbed transport).

Each test names the acceptance criterion it proves. The acceptance criteria of this
story carry no ``UC-nnn.ACn`` ids (the story has no use case), so the plan tags them
with the NFR the criterion realises: AC1/AC2 → NFR-2, AC3/AC4/AC7 → NFR-3, AC6 →
NFR-2 + NFR-3.
"""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
import sqlalchemy as sa
from cryptography.fernet import Fernet

from app.api.rate_limit import booking_rate_limiter
from app.loadtest import (
    CAVEAT,
    CONFIRM_P95_LIMIT_MS,
    NFR3_BOOKINGS,
    NFR3_VISITORS,
    SLOT_LIST_P95_LIMIT_MS,
    LoadTestOptions,
    LoadTestReport,
    LoadTestSettings,
    LocalRunRefused,
    check,
    ensure_empty_database,
    percentile,
    render_report,
    run_http_scenario,
    run_local_scenario,
)
from app.loadtest import scenario as loadtest_scenario
from app.loadtest.scenario import booking_payload, slot_starts_from, visitor_email
from app.repository import tables
from app.service.busy_cache import BusyTimeCache

# A valid Fernet key for the local scenario's encryption (generated, never committed).
_TEST_KEY = Fernet.generate_key().decode()


def _seed_settings(url: str) -> None:
    """Seed the single ``settings`` row the slots/booking endpoints need."""
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.settings))
            conn.execute(
                sa.insert(tables.settings).values(
                    business_timezone="Europe/Amsterdam",
                    slot_length_minutes=30,
                    business_phone="01234 567890",
                    business_address="1 Main Street, Amsterdam",
                    owner_notification_email="owner@example.com",
                )
            )


def _seed_appointment(url: str) -> None:
    """Insert one Booked appointment row so ``ensure_empty_database`` must refuse."""
    start = datetime.now(UTC) + timedelta(hours=3)
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.appointments).values(
                    reference="APT-9001",
                    start_time=start,
                    end_time=start + timedelta(minutes=30),
                    status="Booked",
                    customer_name="Existing Customer",
                    customer_email="existing@example.com",
                    customer_phone=None,
                    note=None,
                    reminder_choice="15_min",
                    reminder_status="Pending",
                    created_at=start,
                    google_event_id=None,
                    google_sync_status="Pending",
                    flagged=False,
                )
            )


def _seed_google_connection(url: str) -> None:
    """Insert one Google connection row so ``ensure_empty_database`` must refuse."""
    with sa.create_engine(url).connect() as conn:
        with conn.begin():
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary",
                    oauth_refresh_token=None,
                    connection_status="connected",
                )
            )


@pytest.fixture
def clean_loadtest_db(applied_migrations: str) -> str:
    """Reset rate-limiter/busy-cache state and empty the two tables the tool guards."""
    booking_rate_limiter.clear()
    BusyTimeCache(applied_migrations).clear()
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
    return applied_migrations


def _report(**overrides) -> LoadTestReport:
    """A clean passing report; overrides trip a specific check (used by AC1/AC6)."""
    base = dict(
        target="http://staging.example.test",
        visitors=100,
        bookings=200,
        percentile=95,
        slot_list_requests=100,
        slot_list_errors=0,
        slot_list_p95_ms=1234.0,
        confirm_successes=200,
        confirm_errors=0,
        confirm_p95_ms=1841.0,
        duration_s=3.1,
    )
    base.update(overrides)
    return LoadTestReport(**base)


# --------------------------------------------------------------------------- AC1 / NFR-2


@pytest.mark.req("NFR-2")
def test_percentile_nearest_rank():
    # AC1: the percentile helper is nearest-rank over sorted samples; empty -> None.
    assert percentile([], 95) is None
    assert percentile([7.0], 95) == 7.0

    # n=10, p=95 -> rank ceil(0.95 * 10) = 10 -> the largest sample.
    samples = [10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0]
    assert percentile(samples, 95) == 100.0

    # n=100, p=95 -> rank 95 (1-indexed) -> the 95th smallest value.
    assert percentile([float(i) for i in range(1, 101)], 95) == 95.0

    # p=100 -> the maximum; nearest-rank median of an even set is the upper middle.
    assert percentile([3.0, 1.0, 2.0], 100) == 3.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.0


@pytest.mark.req("NFR-2")
def test_report_applies_nfr2_limits():
    # AC1: the limits are fixed at 1500 ms / 2000 ms and the derived flags flip exactly
    # at the bounds (strictly-below passes, at-or-above fails).
    assert SLOT_LIST_P95_LIMIT_MS == 1500
    assert CONFIRM_P95_LIMIT_MS == 2000

    assert _report(slot_list_p95_ms=1499.9).slot_list_ok is True
    assert _report(slot_list_p95_ms=1500.0).slot_list_ok is False
    assert _report(slot_list_p95_ms=1500.1).slot_list_ok is False

    assert _report(confirm_p95_ms=1999.9).confirm_ok is True
    assert _report(confirm_p95_ms=2000.0).confirm_ok is False
    assert _report(confirm_p95_ms=2000.1).confirm_ok is False


@pytest.mark.req("NFR-2")
def test_report_fails_on_missing_sample_or_errored_request():
    # AC1/AC6: a missing timing sample or any errored request fails its check.
    assert _report(slot_list_p95_ms=None).slot_list_ok is False
    assert _report(confirm_p95_ms=None).confirm_ok is False
    assert _report(slot_list_errors=1).slot_list_ok is False
    assert _report(confirm_errors=1).confirm_ok is False


@pytest.mark.req("NFR-2")
def test_render_report_prints_slot_and_confirm_p95():
    # AC1 (render): both phase p95 numbers appear in the human-readable output.
    text = render_report(_report())
    assert "1234" in text
    assert "1841" in text


def test_render_report_ends_with_caveat():
    # AC5: the last line is exactly the indicative-only caveat, never go-live evidence.
    text = render_report(_report())
    assert text.rstrip().endswith(CAVEAT)
    assert text.strip().splitlines()[-1] == CAVEAT
    assert "R-TEST-2 go-live evidence" in CAVEAT


@pytest.mark.req("NFR-2", "NFR-3")
def test_check_flags_every_failure_mode():
    # AC6 (``check`` half): any threshold breach, error or missing sample -> False;
    # a clean report -> True.
    assert check(_report()) is True
    assert check(_report(slot_list_p95_ms=1500.0)) is False
    assert check(_report(confirm_p95_ms=2000.0)) is False
    assert check(_report(slot_list_errors=1)) is False
    assert check(_report(confirm_errors=1)) is False
    assert check(_report(slot_list_p95_ms=None)) is False
    assert check(_report(confirm_p95_ms=None)) is False
    assert check(_report(confirm_successes=199)) is False


# ----------------------------------------------------------------------- AC2 / NFR-2


@pytest.mark.req("NFR-2")
def test_local_scenario_fakes_google_and_email(monkeypatch, clean_loadtest_db):
    # AC2: run_local_scenario exercises Confirm's Google free/busy re-check with Google
    # and email faked at the boundary — never real Google/email. These recording fakes
    # are the seam the local scenario drives, so they also prove the re-check ran.
    url = clean_loadtest_db
    _seed_settings(url)

    calls = {"access_token": 0, "freebusy": 0}

    def fake_recheck_access_token(refresh_token, client_id, client_secret):
        calls["access_token"] += 1
        return "fixed-access-token"

    def fake_recheck_freebusy(calendar_id, access_token, time_min, time_max, cached):
        calls["freebusy"] += 1
        return cached

    monkeypatch.setattr(
        "app.integrations.google_calendar.recheck_access_token", fake_recheck_access_token
    )
    monkeypatch.setattr("app.integrations.google_calendar.recheck_freebusy", fake_recheck_freebusy)

    options = LoadTestOptions(base_url="http://local", visitors=3, bookings=3)
    report = run_local_scenario(options, database_url=url, encryption_key=_TEST_KEY)

    assert report.confirm_successes == options.bookings
    assert report.confirm_errors == 0
    assert report.slot_list_errors == 0
    # The free/busy re-check ran: Confirm reached both faked boundaries.
    assert calls["access_token"] >= 1
    assert calls["freebusy"] >= 1


# ----------------------------------------------------------------------- AC3 / NFR-3


@pytest.mark.req("NFR-3")
def test_defaults_are_nfr3():
    # AC3: the tool defaults are exactly NFR-3's 100 visitors / 200 bookings.
    assert NFR3_VISITORS == 100
    assert NFR3_BOOKINGS == 200
    options = LoadTestOptions(base_url="http://staging.example.test")
    assert options.visitors == 100 == NFR3_VISITORS
    assert options.bookings == 200 == NFR3_BOOKINGS
    assert options.percentile == 95
    assert options.slot_list_path == "/ui/api/slots"
    assert options.bookings_path == "/ui/api/bookings"


@pytest.mark.req("NFR-3")
def test_loadtest_settings_defaults(monkeypatch):
    # AC3: LoadTestSettings mirrors the NFR-3 defaults and reads an empty base URL.
    for name in (
        "LOADTEST_BASE_URL",
        "LOADTEST_VISITORS",
        "LOADTEST_BOOKINGS",
        "LOADTEST_PERCENTILE",
    ):
        monkeypatch.delenv(name, raising=False)
    settings = LoadTestSettings()
    assert settings.loadtest_base_url == ""
    assert settings.loadtest_visitors == 100
    assert settings.loadtest_bookings == 200
    assert settings.loadtest_percentile == 95


@pytest.mark.req("NFR-3")
def test_local_scenario_reports_counts(clean_loadtest_db):
    # AC3: a run reports visits and bookings independently (counts are not conflated).
    url = clean_loadtest_db
    _seed_settings(url)

    visitors, bookings = 4, 3
    options = LoadTestOptions(base_url="http://local", visitors=visitors, bookings=bookings)
    report = run_local_scenario(options, database_url=url, encryption_key=_TEST_KEY)

    assert report.visitors == visitors
    assert report.slot_list_requests == visitors
    assert report.bookings == bookings
    assert report.confirm_successes == bookings
    assert report.confirm_errors == 0
    assert report.slot_list_errors == 0


# ----------------------------------------------------------------------- AC4 / NFR-3


@pytest.mark.req("NFR-3")
def test_confirms_distinct_and_capacity_ok(clean_loadtest_db):
    # AC4: each virtual visitor uses a distinct email and slot, so the NFR-9 rate limit
    # and the 2-upcoming-per-email limit do not interfere, and capacity_ok is True.
    url = clean_loadtest_db
    _seed_settings(url)

    visitors = bookings = 3
    options = LoadTestOptions(base_url="http://local", visitors=visitors, bookings=bookings)
    report = run_local_scenario(options, database_url=url, encryption_key=_TEST_KEY)

    assert report.confirm_successes == bookings
    assert report.capacity_ok is True
    assert report.ok is True

    with sa.create_engine(url).connect() as conn:
        rows = conn.execute(
            sa.select(tables.appointments.c.customer_email, tables.appointments.c.start_time)
        ).fetchall()
    visitor_emails = {visitor_email(i) for i in range(visitors)}
    assert len(rows) == bookings
    # Every booking carries a distinct visitor's email (so the 2-upcoming-per-email
    # limit never fires), and every booking holds a distinct slot (INV-1).
    assert {row.customer_email for row in rows} <= visitor_emails
    assert len({row.start_time for row in rows}) == bookings


# ----------------------------------------------------------------------- AC7 / NFR-3


@pytest.mark.req("NFR-3")
def test_local_refuses_on_nonempty_database_empty_db_is_ok(clean_loadtest_db):
    # AC7: an empty database passes the pre-flight unchanged.
    ensure_empty_database(clean_loadtest_db)


@pytest.mark.req("NFR-3")
def test_local_refuses_on_nonempty_database_with_appointment(clean_loadtest_db):
    # AC7: any appointment row refuses the local run with the disposable-DB message.
    url = clean_loadtest_db
    _seed_appointment(url)

    with pytest.raises(LocalRunRefused) as exc:
        ensure_empty_database(url)
    assert str(exc.value).endswith("use an empty, disposable database.")


@pytest.mark.req("NFR-3")
def test_local_refuses_on_nonempty_database_with_google_connection(clean_loadtest_db):
    # AC7: any Google connection row refuses the local run with the same message.
    url = clean_loadtest_db
    _seed_google_connection(url)

    with pytest.raises(LocalRunRefused) as exc:
        ensure_empty_database(url)
    assert str(exc.value).endswith("use an empty, disposable database.")


# ----------------------------------------------------------------- step interfaces (S1)


def test_visitor_email_is_distinct_and_well_formed():
    # Distinct per-visitor emails underpin AC4 (and the 2-upcoming-per-email safety).
    assert visitor_email(0) == "loadtest-0@invalid.test"
    assert visitor_email(7) == "loadtest-7@invalid.test"
    assert len({visitor_email(i) for i in range(100)}) == 100


@pytest.mark.req("EX-WEB-3")
def test_booking_payload_matches_ex_web_3_shape():
    # The Confirm POST body uses the EX-WEB-3 shape the BFF ``BookingRequest`` expects.
    payload = booking_payload("loadtest-1@invalid.test", "2026-12-01T10:00:00Z")
    assert set(payload) == {"name", "email", "phone", "note", "reminder", "slot", "captchaToken"}
    assert payload["email"] == "loadtest-1@invalid.test"
    assert payload["phone"] is None
    assert payload["note"] is None
    assert payload["reminder"] == "15_min"
    assert payload["slot"] == "2026-12-01T10:00:00Z"
    assert payload["captchaToken"] is None
    assert isinstance(payload["name"], str) and len(payload["name"]) >= 2


def test_slot_starts_from_flattens_days():
    # AC3/AC4: the driver derives distinct slot starts from the slot-list view.
    body = {
        "days": [
            {
                "date": "2026-12-01",
                "times": ["09:00", "09:30"],
                "slots": [
                    {"start": "2026-12-01T09:00:00Z", "end": "2026-12-01T09:30:00Z"},
                    {"start": "2026-12-01T09:30:00Z", "end": "2026-12-01T10:00:00Z"},
                ],
            },
            {
                "date": "2026-12-02",
                "times": ["09:00"],
                "slots": [
                    {"start": "2026-12-02T09:00:00Z", "end": "2026-12-02T09:30:00Z"},
                ],
            },
        ]
    }
    assert slot_starts_from(body) == [
        "2026-12-01T09:00:00Z",
        "2026-12-01T09:30:00Z",
        "2026-12-02T09:00:00Z",
    ]


@pytest.mark.req("NFR-2", "NFR-3")
def test_run_http_scenario_collects_samples(monkeypatch):
    # Step S1: run_http_scenario drives a live base URL through the real driver and
    # build_report, producing the slot-list and Confirm counts plus both p95 readings.
    visitors, bookings = 3, 5
    starts = [f"2026-12-{day:02d}T10:00:00Z" for day in range(1, bookings + 1)]

    def handler(request):
        if request.method == "GET":
            body = {
                "days": [
                    {
                        "date": "2026-12-01",
                        "times": ["10:00"],
                        "slots": [{"start": start, "end": start} for start in starts],
                    }
                ]
            }
            return httpx.Response(200, json=body)
        return httpx.Response(201, json={"ok": True})

    real_client = httpx.AsyncClient

    def factory(*, base_url=None, **kwargs):
        return real_client(transport=httpx.MockTransport(handler), base_url=base_url)

    monkeypatch.setattr(loadtest_scenario.httpx, "AsyncClient", factory)

    options = LoadTestOptions(base_url="http://staging.test", visitors=visitors, bookings=bookings)
    report = run_http_scenario(options)

    assert report.target == "http://staging.test"
    assert report.visitors == visitors
    assert report.bookings == bookings
    assert report.slot_list_requests == visitors
    assert report.slot_list_errors == 0
    assert report.confirm_successes == bookings
    assert report.confirm_errors == 0
    assert report.slot_list_p95_ms is not None
    assert report.confirm_p95_ms is not None
    assert report.ok is True
