Status: ready

Use case: none
Criteria: P7, X1, NFR-4, NFR-7
Pattern: P7
Spec impact: none

## Summary
Build the single lightweight scheduler process `python -m app.jobs.scheduler`: a plain loop
over a fixed job table (name, interval or daily local time, callable) with no new dependency,
that ticks each due job with `now`, isolates failures, and writes a heartbeat so
`/health/ready` reports the scheduler's last beat. It also moves the sender wiring duplicated
in `app.main` and `app.jobs.daily_update.main` into one shared composition function.

## Interfaces
Tests are written against these before the code exists.

**Shared sender composition** — `app/jobs/wiring.py`
- `register_senders(settings: Settings) -> None` — registers `EmailServiceSender` under
  `EMAIL_CHANNEL` from `settings`; called by `app.main.create_app`, `app.jobs.daily_update.main`
  and `app.jobs.scheduler.main`.

**Scheduler** — `app/jobs/scheduler.py`
- `@dataclass(frozen=True) class Job`: `name: str`, `func: Callable[[str, datetime], Any]`,
  `interval: timedelta | None = None`, `daily_at: str | None = None` (exactly one schedule set).
- `REGISTERED_JOBS: tuple[Job, ...]` — outbox drain (`interval=60s`),
  daily update (`daily_at="07:00"`), retention (`daily_at="03:00"`).
- `class Scheduler`:
  - `__init__(self, database_url: str, timezone: str, jobs: Sequence[Job] = REGISTERED_JOBS, *, now: datetime)`
    computes each job's initial next-due instant (interval: first tick at/after `now`;
    daily: next business-local `daily_at` at/after `now`).
  - `tick(self, now: datetime) -> list[JobOutcome]` — for each job whose next-due `<= now`,
    call `job.func(database_url, now)`; on exception log `error` under the run's trace id
    (`layer="jobs"`, `event="job_error"`, `job=<name>`) and keep going; then advance next-due
    (interval: `now + interval`; daily: next local `daily_at` strictly after `now`).
    Returns one `JobOutcome` per job run.
  - `run_forever(self) -> None` — loop: `now = datetime.now(UTC)`; `try: self.tick(now)`
    `finally: write_heartbeat(database_url, now)`; `time.sleep(5)`.
- `@dataclass(frozen=True) class JobOutcome`: `name: str`, `ok: bool`, `error: str | None = None`.
- `main(argv: list[str] | None = None) -> int` — `Settings()`, `register_senders(settings)`,
  read `get_settings(settings.database_url).business_timezone`, build and `run_forever()` a
  `Scheduler`; a missing settings row logs `error` and returns 2.

**Jobs** (existing `run` signatures are unchanged; two gain the P7 lock)
- `app.jobs.outbox.run(database_url, now, *, limit=100) -> OutboxRun` — now takes
  `try_advisory_lock(database_url, "outbox")`; busy → log "skipped" and return `OutboxRun()`.
- `app.jobs.retention.run(database_url, now) -> RetentionRun` — now takes
  `try_advisory_lock(database_url, "retention")`; busy → log "skipped" and return `RetentionRun()`.
- `app.jobs.daily_update.run(database_url, now) -> DailyUpdateResult` — unchanged.

**Heartbeat** — `app/repository/jobs.py`
- `write_heartbeat(database_url, now) -> None` — upsert the single `scheduler_heartbeat` row
  (`id = 1`) with `last_beat_at = now`.
- `read_heartbeat(database_url) -> datetime | None` — return `last_beat_at`, or `None` unset.

**Readiness** — `app/service/health.py`
- `_HEARTBEAT_MAX_AGE: timedelta = timedelta(seconds=60)`.
- `is_ready(database_url) -> bool` — `True` iff `db.ping(database_url)` and
  `read_heartbeat(database_url)` is not `None` and within 60 s of `datetime.now(UTC)`.

**HTTP (shapes unchanged)**
- `GET /health/live` → `200 {"status": "ok"}`.
- `GET /health/ready` → `200 {"status": "ok"}` when DB answers and the heartbeat is fresh;
  else `503` problem+json, exactly `{"status": 503, "title": "not ready", "traceId": "<32 hex>"}`.

**Table** — `scheduler_heartbeat`: `id` integer PK (fixed value 1), `last_beat_at` timestamptz
NOT NULL; migration `0006_scheduler_heartbeat`.

## Files to change
- `app/jobs/scheduler.py` — **new**: Job/JobOutcome/Scheduler, REGISTERED_JOBS, `tick`,
  `run_forever`, `main`, `_POLL_SECONDS = 5` and the daily-occurrence helper (DST-correct, via
  `app.service.times.local_to_utc`).
- `app/jobs/wiring.py` — **new**: shared `register_senders`.
- `app/main.py` — replace the inline `EmailServiceSender` block with `register_senders(resolved)`.
- `app/jobs/daily_update.py` — `main` uses `register_senders` instead of its inline wiring.
- `app/jobs/outbox.py` — `run` takes the `"outbox"` advisory lock; skipped path returns zeros.
- `app/jobs/retention.py` — `run` takes the `"retention"` advisory lock; skipped path returns zeros.
- `app/repository/jobs.py` — add `write_heartbeat` / `read_heartbeat`.
- `app/repository/tables.py` — add the `scheduler_heartbeat` table (platform infra, like `sessions`).
- `app/service/health.py` — `is_ready` also requires a fresh scheduler heartbeat.
- `migrations/versions/0006_scheduler_heartbeat.py` — **new**: the `scheduler_heartbeat` table.

## Size
Files: 14 (10 above + 4 test files)
Diff lines: ~450 (tests included)

## Steps
```yaml
- id: S1
  title: Scheduler heartbeat and readiness
  depends_on: []
  files: [migrations/versions/0006_scheduler_heartbeat.py, app/repository/tables.py,
          app/repository/jobs.py, app/service/health.py]
  done_when: "write_heartbeat/read_heartbeat round-trip and is_ready return 200/503 semantics:
    fresh beat → True, stale/missing beat or unreachable DB → False; /health/ready shape unchanged."

- id: S2
  title: Shared sender composition
  depends_on: []
  files: [app/jobs/wiring.py, app/main.py, app/jobs/daily_update.py]
  done_when: "register_senders wires EMAIL_CHANNEL once; existing email/daily-update and booking
    tests still dispatch through the outbox sender."

- id: S3
  title: Advisory locks on the outbox drain and retention run
  depends_on: [S1]
  files: [app/jobs/outbox.py, app/jobs/retention.py]
  done_when: "holding the job lock makes outbox.run / retention.run log 'skipped' and return an
    all-zero result; existing outbox and retention tests still pass."

- id: S4
  title: Scheduler process (tick, loop and entry point)
  depends_on: [S1, S2, S3]
  files: [app/jobs/scheduler.py]
  done_when: "tick(fixed_now) runs each due job exactly once, isolates a raising job, reschedules
    correctly in the business timezone; python -m app.jobs.scheduler starts the loop and writes
    heartbeats."
```

## Acceptance criteria
1. **[P7]** `Scheduler.tick(now)` runs each job due at `now` exactly once with that `now`, and
   reschedules it — every 60 s for the outbox drain, at the next business-local occurrence for
   the daily jobs.
2. **[P7]** Each job runs single-flight under its own advisory lock (`outbox`, `daily_update`,
   `retention`); a concurrently-held lock skips it, and one raising job is logged `error` with
   its run's trace id while the remaining jobs still run.
3. **[X1, NFR-7]** Every run starts its own trace; the scheduler writes one heartbeat per loop;
   `service.health.is_ready` is `True` only when Postgres answers and the last beat is within 60 s,
   so `/health/ready` returns the documented 200/503.
4. **[NFR-4, P7]** The outbox drain is registered every minute, the daily update at 07:00
   business-local and retention daily at 03:00 business-local, computed in the business time zone
   and compared in UTC.

## Test plan
- AC1 — `tests/test_scheduler.py`: build a `Scheduler` with stub job funcs and a fixed `now`;
  assert due jobs run once with `now`, non-due jobs don't, and next-due advances (60 s interval;
  today→tomorrow for daily across a DST boundary using `app.service.times.local_to_utc`).
- AC2 — `tests/test_scheduler.py` + `tests/test_jobs_repository.py` + `tests/test_outbox_jobs.py`:
  tick with one raising func logs under a fresh trace id and still runs the next job; holding
  `try_advisory_lock` on `outbox`/`retention`/`daily_update` makes the run skip with a zeroed result.
- AC3 — `tests/test_scheduler.py`, `tests/test_jobs_repository.py`, `tests/test_readiness.py`,
  `tests/test_health.py`: `write_heartbeat`→`read_heartbeat` round-trip; `is_ready` True with a
  fresh beat + reachable DB, False with a stale/absent beat or unreachable DB; `/health/ready`
  returns 200/503 with the exact shapes (tag `X1`, `NFR-7`).
- AC4 — `tests/test_scheduler.py`: `REGISTERED_JOBS` names and schedules match (outbox 60 s,
  daily update 07:00, retention 03:00), and the daily-occurrence helper maps a business-local
  time to the correct UTC instant (tag `P7`, `NFR-4`).

## Risks and assumptions
- Retention's daily time is not pinned by any spec; I assumed **03:00 business-local**. If the
  owner wants another time it is a one-line change in `REGISTERED_JOBS`.
- The scheduler requires a seeded `settings` row to start (it reads `business_timezone` to
  schedule daily jobs); a missing row logs and exits 2. This is the same precondition the daily
  update already has.
- Choosing a plain loop with `_POLL_SECONDS = 5` and a 60 s readiness window is a scheduling
  detail, not a spec value; both are named constants.
- The heartbeat table is operational platform infrastructure (like `sessions`), so it is not a
  canonical entity and needs no entry in `persistence.yaml`/`canonical.yaml`.
- The `job_runs` table (P7 idempotent-per-period / catch-up) is explicitly out of scope and is a
  later story; the scheduler's per-process in-memory next-due state is the only record, so a
  scheduler restart may re-run a daily job that already ran that day (daily update's stable
  idempotency key limits the blast radius).

I chose **Status: ready**.