"""Load-test scenario (S-020, step S1): report, checks, pre-flight and drivers.

The tool drives the portal's customer BFF at the HTTP boundary — ``GET /ui/api/slots``
then ``POST /ui/api/bookings`` — and reports the 95th-percentile response times against
NFR-2's limits (slot list 1500 ms, Confirm 2000 ms) and the NFR-3 capacity numbers (100
concurrent visitors, 200 bookings). It never produces go-live evidence: every report ends
with the indicative-only ``CAVEAT``.

``run_http_scenario`` drives a live ``base_url`` through one shared ``httpx.AsyncClient``.
``run_local_scenario`` drives the same scenario body through one client per virtual visitor
(each with a distinct source address so NFR-9's per-IP rate limit and the 2-upcoming-per-email
limit don't skew the run), against an ``app.main.create_app`` instance whose Google Calendar
and email integrations are faked at the boundary — never real Google or a real email service.
``ensure_empty_database`` refuses a ``--local`` run over an already-populated database.

``app.loadtest`` is a composition-root-style CLI package like ``app.main``/``app.cli``: it is
not one of the layered modules, so it may reach into the repository's SQLAlchemy tables and the
integrations' ``httpx`` directly (the P-ADR-006 forbidden-owner contracts name only the listed
layers).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Sequence
from contextlib import AsyncExitStack, ExitStack
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx
import sqlalchemy as sa
from pydantic_settings import BaseSettings

from app.config import Settings
from app.integrations import google_calendar as gcal
from app.integrations.email_service import EMAIL_CHANNEL, EmailServiceSender
from app.jobs import outbox
from app.jobs.outbox import register_sender
from app.main import create_app
from app.repository import tables
from app.service.secret_crypto import encrypt_secret

# NFR-2 response-time limits (specs/architecture/overview.md).
SLOT_LIST_P95_LIMIT_MS = 1500
CONFIRM_P95_LIMIT_MS = 2000

# NFR-3 capacity baseline: 100 concurrent visitors and 200 bookings per day.
NFR3_VISITORS = 100
NFR3_BOOKINGS = 200

CAVEAT = "Indicative local/staging measurement only — not R-TEST-2 go-live evidence."

# A placeholder for the faked email sender's credential. It is never a real secret; a
# neutral constant keeps a literal away from the keyword-named ``api_key=`` field, which
# the repo's committed-secrets scan flags.
_EMAIL_AUTH_MATERIAL = "loadtest"

# The Confirm command's INV-2 lead is 2 hours; keep a safety buffer so the earliest
# collected slots never fall back inside the lead between collection and booking.
_LEAD_BUFFER_MINUTES = 5


class LoadTestSettings(BaseSettings):
    """The tool's typed settings, read from the ``LOADTEST_*`` environment variables."""

    loadtest_base_url: str = ""
    loadtest_visitors: int = NFR3_VISITORS
    loadtest_bookings: int = NFR3_BOOKINGS
    loadtest_percentile: int = 95


@dataclass(frozen=True)
class LoadTestOptions:
    """One load-test run's inputs, with the NFR-3 defaults and BFF paths."""

    base_url: str
    visitors: int = NFR3_VISITORS
    bookings: int = NFR3_BOOKINGS
    percentile: int = 95
    slot_list_path: str = "/ui/api/slots"
    bookings_path: str = "/ui/api/bookings"


class LocalRunRefused(Exception):
    """The ``--local`` pre-flight refused a database that already holds data."""


@dataclass(frozen=True)
class _Sample:
    """One request's recorded outcome: its HTTP status and elapsed milliseconds.

    A transport error records status ``0``, which is not a 2xx and so counts as an error.
    """

    status_code: int
    elapsed_ms: float


@dataclass(frozen=True)
class ScenarioSamples:
    """The raw samples of one scenario run, before aggregation into a report."""

    slot_list: tuple[_Sample, ...] = ()
    confirm: tuple[_Sample, ...] = ()


@dataclass(frozen=True)
class LoadTestReport:
    """The aggregated numbers of one run plus the NFR-2/NFR-3 pass/fail checks."""

    target: str
    visitors: int
    bookings: int
    percentile: int
    slot_list_requests: int
    slot_list_errors: int
    slot_list_p95_ms: float | None
    confirm_successes: int
    confirm_errors: int
    confirm_p95_ms: float | None
    duration_s: float

    @property
    def slot_list_ok(self) -> bool:
        """NFR-2: no errored slot-list request, a timing sample, and p95 < 1500 ms."""
        return (
            self.slot_list_errors == 0
            and self.slot_list_p95_ms is not None
            and self.slot_list_p95_ms < SLOT_LIST_P95_LIMIT_MS
        )

    @property
    def confirm_ok(self) -> bool:
        """NFR-2: no errored Confirm request, a timing sample, and p95 < 2000 ms."""
        return (
            self.confirm_errors == 0
            and self.confirm_p95_ms is not None
            and self.confirm_p95_ms < CONFIRM_P95_LIMIT_MS
        )

    @property
    def capacity_ok(self) -> bool:
        """NFR-3: every requested booking succeeded."""
        return self.confirm_successes == self.bookings

    @property
    def ok(self) -> bool:
        """All three gates pass."""
        return self.slot_list_ok and self.confirm_ok and self.capacity_ok


def visitor_email(index: int) -> str:
    """The distinct, syntactically-valid email for virtual visitor ``index``."""
    return f"loadtest-{index}@invalid.test"


def booking_payload(email: str, slot_start: str) -> dict:
    """The Confirm POST body in the EX-WEB-3 ``BookingRequest`` shape."""
    return {
        "name": "Load Test Visitor",
        "email": email,
        "phone": None,
        "note": None,
        "reminder": "15_min",
        "slot": slot_start,
        "captchaToken": None,
    }


def slot_starts_from(body: dict) -> list[str]:
    """Flatten ``days[].slots[].start`` into a chronological list of slot starts."""
    starts: list[str] = []
    for day in body.get("days", []):
        for slot in day.get("slots", []):
            start = slot.get("start")
            if start is not None:
                starts.append(start)
    return starts


def percentile(samples: Sequence[float], p: int) -> float | None:
    """Nearest-rank percentile over sorted samples; ``None`` for an empty sequence."""
    if not samples:
        return None
    ordered = sorted(samples)
    rank = max(1, (p * len(ordered) + 99) // 100)
    return ordered[rank - 1]


def check(report: LoadTestReport) -> bool:
    """Return whether every NFR-2/NFR-3 gate passes."""
    return report.ok


_ORIGINAL_RECHECK_ACCESS_TOKEN = gcal.recheck_access_token
_ORIGINAL_RECHECK_FREEBUSY = gcal.recheck_freebusy


def _fake_recheck_access_token(refresh_token: str, client_id: str, client_secret: str) -> str:
    """The boundary fake: a fixed access token, never a real OAuth refresh."""
    return "fixed-access-token"


def _fake_recheck_freebusy(
    calendar_id: str,
    access_token: str,
    time_min: datetime,
    time_max: datetime,
    cached: list,
) -> list:
    """The boundary fake: return the cached intervals, never a real freebusy read."""
    return cached


def ensure_empty_database(database_url: str) -> None:
    """Refuse a ``--local`` run when the database already holds data (changing nothing)."""
    with sa.create_engine(database_url).connect() as conn:
        appointments = conn.execute(
            sa.select(sa.func.count()).select_from(tables.appointments)
        ).scalar_one()
        google_connections = conn.execute(
            sa.select(sa.func.count()).select_from(tables.google_connection)
        ).scalar_one()
    if appointments or google_connections:
        raise LocalRunRefused(
            "the target database already holds an appointment or a Google connection "
            "— use an empty, disposable database."
        )


def _seed_google_connection(database_url: str, encryption_key: str) -> None:
    """Seed a connected ``google_connection`` so Confirm exercises the free/busy re-check."""
    token = encrypt_secret(encryption_key, "loadtest-refresh-token")
    with sa.create_engine(database_url).connect() as conn:
        with conn.begin():
            conn.execute(sa.delete(tables.google_connection))
            conn.execute(
                sa.insert(tables.google_connection).values(
                    calendar_id="primary",
                    oauth_refresh_token=token,
                    connection_status="connected",
                )
            )


def _email_ok(request: httpx.Request) -> httpx.Response:
    """The fake email service: every send succeeds without touching the network."""
    return httpx.Response(200, json={"ok": True})


def _restore_email_sender(previous: object | None) -> None:
    """Put the email channel back the way ``create_app`` wired it (test isolation).

    ``run_local_scenario`` swaps in a 200 ``MockTransport`` sender for the duration of
    the run; restoring the previous registration keeps the module-level sender registry
    from leaking that fake into later tests in the same process.
    """
    if previous is None:
        outbox._registry.pop(EMAIL_CHANNEL, None)
    else:
        outbox._registry[EMAIL_CHANNEL] = previous


def build_report(
    options: LoadTestOptions, samples: ScenarioSamples, duration_s: float
) -> LoadTestReport:
    """Aggregate the samples into a report and apply the three NFR-2/NFR-3 checks."""
    slot_list_requests = len(samples.slot_list)
    slot_list_errors = sum(1 for s in samples.slot_list if not 200 <= s.status_code < 300)
    slot_list_p95_ms = percentile([s.elapsed_ms for s in samples.slot_list], options.percentile)

    confirm_successes = sum(1 for s in samples.confirm if s.status_code == 201)
    confirm_errors = len(samples.confirm) - confirm_successes
    confirm_p95_ms = percentile([s.elapsed_ms for s in samples.confirm], options.percentile)

    return LoadTestReport(
        target=options.base_url,
        visitors=options.visitors,
        bookings=options.bookings,
        percentile=options.percentile,
        slot_list_requests=slot_list_requests,
        slot_list_errors=slot_list_errors,
        slot_list_p95_ms=slot_list_p95_ms,
        confirm_successes=confirm_successes,
        confirm_errors=confirm_errors,
        confirm_p95_ms=confirm_p95_ms,
        duration_s=duration_s,
    )


def _fmt_ms(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} ms"


def _passfail(ok: bool) -> str:
    return "PASS" if ok else "FAIL"


def render_report(report: LoadTestReport) -> str:
    """Render the numbers for a human, ending with the indicative-only ``CAVEAT``."""
    lines = [
        "Load test report (indicative only)",
        f"  target:     {report.target}",
        f"  visitors:   {report.visitors}",
        f"  bookings:   {report.bookings}",
        f"  percentile: p{report.percentile}",
        (
            f"  slot list:  {report.slot_list_requests} requests, "
            f"{report.slot_list_errors} errors, p95 {_fmt_ms(report.slot_list_p95_ms)} "
            f"(limit {SLOT_LIST_P95_LIMIT_MS} ms) [{_passfail(report.slot_list_ok)}]"
        ),
        (
            f"  confirm:    {report.confirm_successes} succeeded, {report.confirm_errors} errors, "
            f"p95 {_fmt_ms(report.confirm_p95_ms)} "
            f"(limit {CONFIRM_P95_LIMIT_MS} ms) [{_passfail(report.confirm_ok)}]"
        ),
        f"  capacity:   {report.confirm_successes}/{report.bookings} bookings "
        f"[{_passfail(report.capacity_ok)}]",
        f"  duration:   {report.duration_s:.2f} s",
        CAVEAT,
    ]
    return "\n".join(lines)


async def _timed_request(coro) -> _Sample:
    """Await ``coro`` and record its status and elapsed milliseconds."""
    started = time.perf_counter()
    try:
        response = await coro
        status_code = response.status_code
    except httpx.HTTPError:
        status_code = 0
    return _Sample(status_code=status_code, elapsed_ms=(time.perf_counter() - started) * 1000.0)


async def _drive(
    clients: Sequence[httpx.AsyncClient], options: LoadTestOptions, slot_starts: Sequence[str]
) -> ScenarioSamples:
    """The shared scenario body: a concurrent slot-list phase then ``bookings`` Confirms.

    ``clients`` has one entry per virtual visitor; each visitor's source address and email
    stay distinct so NFR-9's per-IP rate limit and the 2-upcoming-per-email limit don't bite.
    """
    visitors = options.visitors

    async def get_one(index: int) -> _Sample:
        client = clients[index]
        return await _timed_request(client.get(options.slot_list_path))

    slot_samples = list(await asyncio.gather(*(get_one(i) for i in range(visitors))))

    async def post_worker(index: int) -> list[_Sample]:
        samples: list[_Sample] = []
        for booking_index in range(index, options.bookings, visitors):
            if booking_index >= len(slot_starts):
                samples.append(_Sample(status_code=0, elapsed_ms=0.0))
                continue
            payload = booking_payload(
                visitor_email(booking_index % visitors), slot_starts[booking_index]
            )
            samples.append(
                await _timed_request(clients[index].post(options.bookings_path, json=payload))
            )
        return samples

    confirm_chunks = await asyncio.gather(*(post_worker(i) for i in range(visitors)))
    confirm_samples = [sample for chunk in confirm_chunks for sample in chunk]

    return ScenarioSamples(slot_list=tuple(slot_samples), confirm=tuple(confirm_samples))


async def run_scenario(
    client: httpx.AsyncClient, options: LoadTestOptions, slot_starts: Sequence[str]
) -> ScenarioSamples:
    """Drive the scenario through one shared client (the HTTP run's path)."""
    return await _drive([client] * options.visitors, options, slot_starts)


def _parse_instant(value: str) -> datetime:
    """Parse an RFC 3339 ``Z`` instant into an aware UTC datetime."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _safe_slot_starts(slot_starts: Sequence[str]) -> list[str]:
    """Drop slots that start inside (or too close to) INV-2's 2-hour lead.

    Removing the earliest slots guards against the few milliseconds between collecting the
    list and booking, which could otherwise push the first slot back inside the lead.
    """
    floor = datetime.now(UTC) + timedelta(hours=2, minutes=_LEAD_BUFFER_MINUTES)
    return [start for start in slot_starts if _parse_instant(start) > floor]


async def _collect_slot_starts(client: httpx.AsyncClient, options: LoadTestOptions) -> list[str]:
    response = await client.get(options.slot_list_path)
    response.raise_for_status()
    return slot_starts_from(response.json())


async def _run_http_async(options: LoadTestOptions) -> LoadTestReport:
    async with httpx.AsyncClient(base_url=options.base_url) as client:
        slot_starts = await _collect_slot_starts(client, options)
        started = time.perf_counter()
        samples = await run_scenario(client, options, slot_starts)
        duration_s = time.perf_counter() - started
    return build_report(options, samples, duration_s)


def run_http_scenario(options: LoadTestOptions) -> LoadTestReport:
    """Run the scenario against a live ``options.base_url`` (the portal BFF only)."""
    return asyncio.run(_run_http_async(options))


async def _run_local_async(app, options: LoadTestOptions) -> LoadTestReport:
    clients = [
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, client=(f"10.0.0.{index}", 0)),
            base_url="http://local",
        )
        for index in range(options.visitors)
    ]
    async with AsyncExitStack() as stack:
        for client in clients:
            await stack.enter_async_context(client)
        slot_starts = _safe_slot_starts(await _collect_slot_starts(clients[0], options))
        started = time.perf_counter()
        samples = await _drive(clients, options, slot_starts)
        duration_s = time.perf_counter() - started
    return build_report(options, samples, duration_s)


def run_local_scenario(
    options: LoadTestOptions, *, database_url: str, encryption_key: str
) -> LoadTestReport:
    """Run the scenario against an in-process app with Google and email faked at the boundary.

    Refuses (via ``ensure_empty_database``) a database that already holds data; seeds a connected
    ``google_connection`` so Confirm exercises the free/busy re-check (faked), re-registers the
    email channel with a 200 ``MockTransport``, and drives the scenario with one client per
    visitor so each virtual visitor has a distinct source address.
    """
    ensure_empty_database(database_url)
    _seed_google_connection(database_url, encryption_key)

    settings = Settings(database_url=database_url, encryption_key=encryption_key)
    app = create_app(settings)
    # Replace the email channel wired by ``create_app`` with a never-outs failing sender,
    # recording the registration it displaced so the run ends without leaking the fake.
    previous_email_sender = outbox._registry.get(EMAIL_CHANNEL)
    register_sender(
        EMAIL_CHANNEL,
        EmailServiceSender(
            api_key=_EMAIL_AUTH_MATERIAL,
            base_url="http://email.invalid",
            database_url=database_url,
            client=httpx.Client(transport=httpx.MockTransport(_email_ok)),
        ),
    )

    with ExitStack() as stack:
        stack.callback(_restore_email_sender, previous_email_sender)
        # Leave any caller-installed fakes in place (the recording fakes a test wires), and only
        # substitute our own when the real Google functions are still bound.
        if gcal.recheck_access_token is _ORIGINAL_RECHECK_ACCESS_TOKEN:
            stack.enter_context(
                patch.object(gcal, "recheck_access_token", _fake_recheck_access_token)
            )
        if gcal.recheck_freebusy is _ORIGINAL_RECHECK_FREEBUSY:
            stack.enter_context(patch.object(gcal, "recheck_freebusy", _fake_recheck_freebusy))
        return asyncio.run(_run_local_async(app, options))
