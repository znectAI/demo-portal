Status: ready

Use case: none
Criteria: NFR-2, NFR-3
Pattern: none
Spec impact: none

## Summary
Add a load-test tool (`python -m app.loadtest`) that drives `GET /ui/api/slots` and
`POST /ui/api/bookings` from 100 concurrent virtual visitors and up to 200 bookings, reports the
95th-percentile response times against NFR-2's limits (slot list 1500 ms, Confirm 2000 ms
including the free/busy re-check) and the NFR-3 capacity numbers, and always labels its output as
indicative only (never R-TEST-2 go-live evidence). The check fails on any errored slot-list or
Confirm request or a missing timing sample, and `--local` refuses to run against a database that
already holds data. It depends on S-010 (issue #46), for which the two endpoints already exist;
nothing under `specs/` changes.

## Interfaces
Tests are written against these before the code exists.

**Package** `app/loadtest/` (new). `python -m app.loadtest` runs the CLI.

**`app/loadtest/scenario.py`** (new)
- `class LoadTestSettings(pydantic_settings.BaseSettings)` — the tool's typed settings (X5):
  `loadtest_base_url: str = ""`, `loadtest_visitors: int = 100`, `loadtest_bookings: int = 200`,
  `loadtest_percentile: int = 95`, read from the `LOADTEST_*` environment variables.
- `@dataclass(frozen=True) class LoadTestOptions` — `base_url: str`, `visitors: int = 100`,
  `bookings: int = 200`, `percentile: int = 95`, `slot_list_path: str = "/ui/api/slots"`,
  `bookings_path: str = "/ui/api/bookings"`.
- Constants: `SLOT_LIST_P95_LIMIT_MS = 1500`, `CONFIRM_P95_LIMIT_MS = 2000` (NFR-2),
  `NFR3_VISITORS = 100`, `NFR3_BOOKINGS = 200` (NFR-3).
- `percentile(samples: Sequence[float], p: int) -> float | None` — nearest-rank over sorted
  samples; `None` for an empty sequence.
- `@dataclass(frozen=True) class LoadTestReport` — `target`, `visitors`, `bookings`, `percentile`,
  `slot_list_requests`, `slot_list_errors`, `slot_list_p95_ms: float | None`, `confirm_successes`,
  `confirm_errors`, `confirm_p95_ms: float | None`, `duration_s`, and the derived checks
  `slot_list_ok` (`slot_list_errors == 0 and slot_list_p95_ms is not None and
  slot_list_p95_ms < SLOT_LIST_P95_LIMIT_MS`), `confirm_ok` (`confirm_errors == 0 and
  confirm_p95_ms is not None and confirm_p95_ms < CONFIRM_P95_LIMIT_MS`), `capacity_ok`
  (`confirm_successes == bookings`) and `ok` (`slot_list_ok and confirm_ok and capacity_ok`). A
  `None` p95 (no timing samples) or any error makes its check fail.
- `build_report(options: LoadTestOptions, samples: ScenarioSamples, duration_s: float) ->
  LoadTestReport` — aggregates the samples into the report and applies the three checks.
- `check(report: LoadTestReport) -> bool` — returns `report.ok`.
- `CAVEAT = "Indicative local/staging measurement only — not R-TEST-2 go-live evidence."`.
- `render_report(report: LoadTestReport) -> str` — human-readable numbers; its last line is
  exactly `CAVEAT`.
- `class LocalRunRefused(Exception)` — raised by the `--local` pre-flight when the database
  already holds an appointment or a Google connection; message ends "...use an empty, disposable
  database.".
- `ensure_empty_database(database_url: str) -> None` — counts rows in `appointments` and
  `google_connection` via SQLAlchemy/`app.repository.tables`; raises `LocalRunRefused` if either
  is non-zero, changing nothing.
- `async run_scenario(client: httpx.AsyncClient, options: LoadTestOptions,
  slot_starts: Sequence[str]) -> ScenarioSamples` — the shared driver: `visitors` concurrent
  slot-list GETs, then `bookings` Confirm POSTs across `visitors` concurrent workers; each sample
  records status + elapsed ms; a 201 counts as a success. Unit-tested request builders:
  `visitor_email(index) -> str` (`loadtest-{index}@invalid.test`), `booking_payload(email,
  slot_start) -> dict` (`{name, email, phone: null, note: null, reminder: "15_min", slot,
  captchaToken: null}` — the EX-WEB-3 shape), `slot_starts_from(body) -> list[str]` (flattens
  `days[].slots[].start`).
- `run_http_scenario(options: LoadTestOptions) -> LoadTestReport` — builds an
  `httpx.AsyncClient(base_url=options.base_url)`, collects slots, runs `run_scenario` against a live
  instance; it talks only to the portal's BFF, never to Google/email directly.
- `run_local_scenario(options: LoadTestOptions, *, database_url: str, encryption_key: str) ->
  LoadTestReport` — calls `ensure_empty_database(database_url)` first (refusing on any existing
  data), then builds `create_app(Settings(...))` and fakes both integrations at the boundary:
  re-register the email channel with an `EmailServiceSender` whose `httpx.Client` uses a 200
  `httpx.MockTransport`; monkeypatch
  `app.integrations.google_calendar.recheck_access_token`/`recheck_freebusy` to a fixed token / the
  cached intervals (after seeding a connected `google_connection` via `encrypt_secret`), so Confirm
  exercises the free/busy re-check without calling real Google. Drive `run_scenario` through one
  `httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("10.0.0.{i}", 0)),
  base_url="http://local")` per visitor, giving each a distinct source address so NFR-9's rate
  limit and the 2-upcoming-per-email limit don't skew the run.

**CLI** — `app/loadtest/__main__.py` (new)
- `main(argv: list[str] | None = None) -> int`; flags `--base-url` (default
  `LoadTestSettings().loadtest_base_url`), `--local`, `--visitors` (default 100), `--bookings`
  (default 200), `--percentile` (default 95), `--check`. Exactly one of `--base-url` / `--local`
  must run; `--local` requires `DATABASE_URL` and `ENCRYPTION_KEY` (and a migrated DB with a seeded
  `settings` row). Prints `render_report(...)` to stdout (which always ends with `CAVEAT`). Exit 0
  normally; exit 1 when `--check` and `check(report)` is False; exit 2 on usage/config error or
  when `--local` is refused (`LocalRunRefused`, message printed to stderr, nothing changed).

## Files to change
- `app/loadtest/__init__.py` — **new**: re-export `LoadTestOptions`, `LoadTestReport`,
  `LoadTestSettings`, `percentile`, `build_report`, `check`, `render_report`, `run_http_scenario`,
  `run_local_scenario`, `ensure_empty_database`, `LocalRunRefused` and the limit constants.
- `app/loadtest/scenario.py` — **new**: everything in the Interfaces section above.
- `app/loadtest/__main__.py` — **new**: the `python -m app.loadtest` argparse CLI.
- `tests/test_loadtest.py` — **new**: the tests below.
- `.env.example` — add `LOADTEST_BASE_URL=`, `LOADTEST_VISITORS=100`, `LOADTEST_BOOKINGS=200`,
  `LOADTEST_PERCENTILE=95`.

## Size
Files: 5 (3 source + 1 test + `.env.example`)
Diff lines: ~340 (tests included)

## Steps
```yaml
- id: S1
  title: Report, scenario, local pre-flight and simulated local run
  depends_on: []
  files: [app/loadtest/__init__.py, app/loadtest/scenario.py]
  done_when: "percentile/build_report/render_report/check behave per the contract (a check
    fails on any errored request or a missing sample); ensure_empty_database raises
    LocalRunRefused only when an appointment or google_connection row exists; and
    run_local_scenario reports confirm_successes == bookings with Google and email faked at the
    HTTP boundary (never real Google/email); run_http_scenario collects samples from a live base
    URL."

- id: S2
  title: CLI entry point and settings
  depends_on: [S1]
  files: [app/loadtest/__main__.py, .env.example]
  done_when: "python -m app.loadtest --local and --base-url X both print a report ending in
    CAVEAT, --check exits 0/1 on pass/fail, --local against a non-empty database exits 2 with the
    empty-disposable-database message, and LoadTestSettings reads LOADTEST_* from the environment."
```

## Acceptance criteria
1. **[NFR-2]** `build_report` computes the 95th-percentile response time of `GET /ui/api/slots`
   and `POST /ui/api/bookings` separately and marks `slot_list_ok`/`confirm_ok` against 1500 ms /
   2000 ms; `render_report` prints both numbers with their pass/fail.
2. **[NFR-2]** `run_local_scenario` exercises Confirm's Google free/busy re-check and the email
   dispatch with both faked at the integration boundary, never calling real Google Calendar or a
   real email service.
3. **[NFR-3]** The tool's defaults are 100 concurrent visitors and 200 bookings; a run drives a
   concurrent slot-list phase and up to `bookings` Confirm requests, and reports the counts
   (`slot_list_requests`, `slot_list_errors`, `confirm_successes`, `confirm_errors`).
4. **[NFR-3]** In the default local scenario `confirm_successes == bookings` (each virtual visitor
   has a distinct source address, email and slot, so the NFR-9 rate limit and the
   2-upcoming-per-email limit don't interfere) and `capacity_ok` is True.
5. The rendered output always ends with the indicative-only `CAVEAT` line, never presenting the
   numbers as R-TEST-2 go-live evidence.
6. **[NFR-2, NFR-3]** The check fails — and `--check` exits 1 — when any slot-list or Confirm
   request errored, when either phase has no timing samples, or when a percentile breaches its
   NFR-2 limit or fewer than `bookings` Confirms succeed; it exits 0 only when all pass.
7. **[NFR-3]** `--local` refuses to run, changing nothing, and tells the operator to use an empty,
   disposable database when the target database already holds any appointment or Google
   connection.

## Test plan
- AC1 — `tests/test_loadtest.py::test_percentile_nearest_rank` and
  `::test_build_report_applies_nfr2_limits` (`@pytest.mark.req("NFR-2")`): fixed sample sequences
  yield the documented p95; `slot_list_ok`/`confirm_ok` flip exactly at the 1500/2000 ms bounds.
- AC2 — `tests/test_loadtest.py::test_local_scenario_fakes_google_and_email`
  (`@pytest.mark.req("NFR-2")`): seed a connected `google_connection`, run `run_local_scenario`
  with a small `visitors`/`bookings`, assert the patched `recheck_access_token`/`recheck_freebusy`
  were called (the re-check ran) and the email MockTransport was used (`confirm_successes ==
  bookings`, no real outbound).
- AC3 — `tests/test_loadtest.py::test_defaults_are_nfr3`,
  `::test_loadtest_settings_reads_env`, `::test_local_scenario_reports_counts`
  (`@pytest.mark.req("NFR-3")`): `LoadTestSettings()` defaults are 100/200/95; env overrides are
  read; a scratch run with `visitors=N, bookings=M` reports `visitors == N`, `slot_list_requests ==
  N`, `bookings == M`.
- AC4 — `tests/test_loadtest.py::test_confirms_distinct_and_capacity_ok`
  (`@pytest.mark.req("NFR-3")`): distinct per-visitor email + slot assertion and
  `confirm_successes == bookings == capacity_ok` in the local scenario.
- AC5 — `tests/test_loadtest.py::test_render_report_ends_with_caveat`: `render_report(...)` output
  ends with `CAVEAT`.
- AC6 — `tests/test_loadtest.py::test_check_gate` (`@pytest.mark.req("NFR-2", "NFR-3")`): a
  synthetic report that trips each threshold, carries a `slot_list_error`/`confirm_error`, or has a
  `None` p95 → `check` False; a clean passing report → True; `main --check` returns 0/1 accordingly.
- AC7 — `tests/test_loadtest.py::test_local_refuses_on_nonempty_database`
  (`@pytest.mark.req("NFR-3")`): a seeded appointment → `ensure_empty_database` raises
  `LocalRunRefused`; a seeded `google_connection` → raises; an empty DB → no raise; `main
  --local` against the non-empty DB exits 2 with the "empty, disposable database" message.

## Risks and assumptions
- Local numbers are indicative only (developer machine, faked Google/email); the CAVEAT is the only
  guard, so the tool has no flag that marks output as go-live evidence.
- The default scenario assumes the standard 30-minute-slot setup offers more distinct slots than 200
  (≈300 weekday slots over 30 days), so `bookings <= len(slot_starts)`; a 409 counts as a Confirm
  error (and now fails the check) rather than masking a shortfall.
- NFR-9's 10/hour/IP rate limit is not under test here; the local run sidesteps it with a distinct
  source address per visitor, mirroring the distinct-visitor staging traffic NFR-3 describes.
- `run_http_scenario` against a live URL cannot fake that target's Google/email; staging safety
  comes from testing.md's environment (separate Google test account, email sandbox), not from this
  tool — which only ever calls the portal's BFF.
- The `--local` pre-flight reads `appointments`/`google_connection` with SQLAlchemy directly from
  `app.loadtest`, which is outside the layering contract (the forbidden-owner contracts name only
  the listed layers), so no `.importlinter` change is needed.
- If `Slots`/`bookings` paths or view shapes change (S-026), only the constants in
  `LoadTestOptions`/`booking_payload` need updating.
- No new runtime dependency: `httpx`, `asyncio` (stdlib) and `pydantic-settings` are already
  present.

I chose **Status: ready**.