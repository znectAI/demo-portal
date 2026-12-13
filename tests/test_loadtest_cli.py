"""Load-test CLI (S-020, step S2) — ``python -m app.loadtest`` entry point.

These tests pin the ``app.loadtest.__main__`` contract from ``docs/plans/issue-51.md``
before the code exists: ``main`` returns 0 normally, 1 when ``--check`` fails, and 2 on
usage/config errors or a refused ``--local`` run; ``--local`` and ``--base-url`` both
print a report ending in the indicative-only ``CAVEAT``; and ``LoadTestSettings`` reads
the ``LOADTEST_*`` environment variables.
"""

from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from cryptography.fernet import Fernet

from app.api.rate_limit import booking_rate_limiter
from app.loadtest import CAVEAT, LoadTestReport, LoadTestSettings
from app.loadtest import __main__ as cli
from app.repository import tables
from app.service.busy_cache import BusyTimeCache

_TEST_KEY = Fernet.generate_key().decode()


def _report(**overrides) -> LoadTestReport:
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


def _seed_settings(url: str) -> None:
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


@pytest.fixture
def clean_loadtest_db(applied_migrations: str) -> str:
    booking_rate_limiter.clear()
    BusyTimeCache(applied_migrations).clear()
    with sa.create_engine(applied_migrations).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.appointments))
            conn.execute(sa.delete(tables.google_connection))
    return applied_migrations


def _stub_run_http(monkeypatch, report: LoadTestReport) -> None:
    """Route ``main``'s HTTP scenario to a fixed report, avoiding a real network call."""

    def fake(options):
        return report

    for target in (
        "app.loadtest.__main__.run_http_scenario",
        "app.loadtest.scenario.run_http_scenario",
        "app.loadtest.run_http_scenario",
    ):
        monkeypatch.setattr(target, fake, raising=False)


# --------------------------------------------------------------------------- AC3 / NFR-3


@pytest.mark.req("NFR-3")
def test_loadtest_settings_reads_env(monkeypatch):
    # AC3: LoadTestSettings reads LOADTEST_* from the environment.
    monkeypatch.setenv("LOADTEST_BASE_URL", "http://env.example.test")
    monkeypatch.setenv("LOADTEST_VISITORS", "17")
    monkeypatch.setenv("LOADTEST_BOOKINGS", "23")
    monkeypatch.setenv("LOADTEST_PERCENTILE", "90")

    settings = LoadTestSettings()
    assert settings.loadtest_base_url == "http://env.example.test"
    assert settings.loadtest_visitors == 17
    assert settings.loadtest_bookings == 23
    assert settings.loadtest_percentile == 90


# --------------------------------------------------------------------------- AC6 / NFR-2, NFR-3


@pytest.mark.req("NFR-2", "NFR-3")
def test_check_gate_main_exits_by_report(monkeypatch, capsys):
    # AC6: ``main --check`` exits 0 only when every check passes, 1 otherwise.
    _stub_run_http(monkeypatch, _report())
    assert cli.main(["--base-url", "http://staging.example.test", "--check"]) == 0

    _stub_run_http(monkeypatch, _report(slot_list_p95_ms=1500.0))
    assert cli.main(["--base-url", "http://staging.example.test", "--check"]) == 1

    # Without --check the same failing report is printed and exits 0.
    _stub_run_http(monkeypatch, _report(slot_list_p95_ms=1500.0))
    assert cli.main(["--base-url", "http://staging.example.test"]) == 0
    assert capsys.readouterr().out.rstrip().endswith(CAVEAT)


# --------------------------------------------------------------------------- AC7 / NFR-3


@pytest.mark.req("NFR-3")
def test_main_local_refuses_on_nonempty_database(monkeypatch, clean_loadtest_db, capsys):
    # AC7: ``--local`` against a non-empty database exits 2 with the empty-disposable
    # message and changes nothing.
    url = clean_loadtest_db
    _seed_appointment(url)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ENCRYPTION_KEY", _TEST_KEY)

    rc = cli.main(["--local"])
    captured = capsys.readouterr()

    assert rc == 2
    assert "empty, disposable database" in captured.err
    with sa.create_engine(url).connect() as conn:
        count = conn.execute(sa.select(sa.func.count()).select_from(tables.appointments)).scalar()
    assert count == 1  # the pre-flight refused without changing anything


# --------------------------------------------------------------------------- step S2 interfaces


def test_main_local_prints_report_ending_in_caveat(monkeypatch, clean_loadtest_db, capsys):
    # S2: ``--local`` runs the scenario and prints a report whose last line is CAVEAT.
    url = clean_loadtest_db
    _seed_settings(url)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("ENCRYPTION_KEY", _TEST_KEY)

    rc = cli.main(["--local", "--visitors", "2", "--bookings", "2"])
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.out.rstrip().endswith(CAVEAT)


def test_main_base_url_prints_report_ending_in_caveat(monkeypatch, capsys):
    # S2: ``--base-url`` prints a report whose last line is CAVEAT (network stubbed).
    _stub_run_http(monkeypatch, _report())

    rc = cli.main(["--base-url", "http://staging.example.test"])
    captured = capsys.readouterr()

    assert rc == 0
    assert captured.out.rstrip().endswith(CAVEAT)


@pytest.mark.parametrize(
    "argv",
    [
        [],  # neither --base-url nor --local (and no LOADTEST_BASE_URL)
        ["--base-url", "http://staging.example.test", "--local"],  # both selectors
    ],
    ids=["neither-selector", "both-selectors"],
)
def test_main_usage_error_exits_2(monkeypatch, argv):
    # S2: exactly one of --base-url / --local may run; a usage error exits 2.
    monkeypatch.delenv("LOADTEST_BASE_URL", raising=False)
    assert cli.main(argv) == 2


@pytest.mark.req("NFR-3")
def test_main_flags_reach_options(monkeypatch):
    # S2: --visitors/--bookings/--percentile/--base-url are threaded into the options.
    captured: dict = {}

    def fake(options):
        captured["options"] = options
        return _report()

    for target in (
        "app.loadtest.__main__.run_http_scenario",
        "app.loadtest.scenario.run_http_scenario",
        "app.loadtest.run_http_scenario",
    ):
        monkeypatch.setattr(target, fake, raising=False)

    rc = cli.main(
        [
            "--base-url",
            "http://staging.example.test",
            "--visitors",
            "7",
            "--bookings",
            "9",
            "--percentile",
            "90",
        ]
    )
    assert rc == 0
    opts = captured["options"]
    assert opts.base_url == "http://staging.example.test"
    assert opts.visitors == 7
    assert opts.bookings == 9
    assert opts.percentile == 90
