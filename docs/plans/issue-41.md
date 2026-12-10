Status: ready

Use case: UC-003
Criteria: UC-003.AC1, UC-003.AC2
Pattern: P7 (with P3 send via the outbox and a P1 read)
Spec impact: none

## Summary
Add the 07:00-local daily booking-update job: compute the previous local day's portal-created
count (cancelled shown separately), the 7-day average and today's scheduled appointments, map
them to a `daily_update` email, enqueue it on the outbox with the 3-attempts-within-1-hour retry
policy, and record the finished period in a new `job_runs` table so repeats are no-ops and S-019
can alert on a missed day. An empty day still sends 0. No scheduler exists yet, so the job is
`run(database_url, now)` (tested with a fixed `now`) plus a `python -m app.jobs.daily_update`
entry point a cron/APScheduler invokes at 07:00 business-local time.

## Interfaces

Config: none new. The job reads `business_timezone` and `owner_notification_email` from the
single `settings` row (S-013) at run time.

Repository — `app/repository/daily_update.py` (new; only this layer imports SQLAlchemy):
- `count_created_between(conn, start_utc, end_utc) -> int` — appointments with `created_at` in
  `[start_utc, end_utc)`, any status (R-RULE-11).
- `count_cancelled_created_between(conn, start_utc, end_utc) -> int` — of those, `status='Cancelled'`.
- `count_scheduled_between(conn, start_utc, end_utc) -> int` — `status='Booked'` and `start_time`
  in `[start_utc, end_utc)`.

Repository — `app/repository/job_runs.py` (new): P7 platform infra, not a canonical entity
(like `outbox`/`sessions`, so it is in `tables.py` but not `persistence.yaml`):
- `take_lock(conn, job_name: str) -> bool` — `SELECT pg_try_advisory_lock(hashtext(:job_name))`.
- `period_finished(conn, job_name: str, period: str) -> bool`.
- `record_finished(conn, job_name, period, counts: dict, trace_id, finished_at) -> None` — INSERT;
  `UNIQUE (job, period)` makes a racing repeat fail-safe.
Table `job_runs`: `id bigint identity PK`, `job text`, `period text` (ISO date, e.g.
`"2026-12-09"`), `finished_at timestamptz`, `counts jsonb`, `trace_id text`, `UNIQUE(job, period)`.
Migration `migrations/versions/0006_job_runs.py` (number from 0006, per PR #71 which adds 0004/0005).

Service — `app/service/times.py` (add): `local_day_window(now_utc, timezone, days_ago=0) ->
tuple[datetime, datetime]` — the UTC half-open interval `[start, end)` of the local calendar day
`days_ago` whole days before `now`'s local day (0 = today, 1 = yesterday), via `ZoneInfo` (the
existing `local_to_utc` DST handling). This is the local-day boundary the story tests.

Service — `app/service/daily_update.py` (new):
- `@dataclass(frozen=True) DailyUpdateSummary`: `period: str`, `booked_yesterday: int`,
  `cancelled: int`, `seven_day_average: float` (rounded to 1 decimal), `scheduled_today: int`.
- `build_summary(database_url, now_utc, timezone) -> DailyUpdateSummary` — `period` = ISO date of
  the previous local day; counts over `local_day_window(..., days_ago=1)` (created/cancelled) and
  `days_ago=0` (scheduled); average = mean created count for `days_ago` 7..1.
- `EMAIL_CHANNEL = "email"` — mirrors `integrations.email_service.EMAIL_CHANNEL` (a test pins
  equality); the service may not import `integrations` (import-linter), so this one string is
  duplicated rather than cross-layered.
- `enqueue_daily_update(database_url, *, summary, owner_email, now_utc) -> None` — calls
  `mapping.to_daily_update_email`; inserts one outbox row in a transaction: channel `email`,
  `idempotency_key=f"daily_update:{summary.period}"`, `retry=RetryPolicy(max_attempts=3)` (default
  60 s base / 1800 s cap, so 3 attempts finish within 1 hour), payload `{"type": "daily_update",
  "appointment_reference": null, "recipient": owner_email, "scheduled_time": now_utc.isoformat(),
  "email": asdict(email)}`. Each send attempt lands in `email_log` via the S-005 sender's
  `record_sent`/`record_failed` (`type=daily_update`, NULL `appointment_reference`).

Mapping — `app/mapping/email_service.py` (add):
- `@dataclass(frozen=True) DailyUpdateEmail`: `to`, `subject`, `text_body`, `html_body`.
- `to_daily_update_email(*, owner_email, subject_date, booked_yesterday, cancelled,
  seven_day_average, scheduled_today) -> DailyUpdateEmail`. `subject = f"Daily booking update —
  {subject_date}"` (`subject_date` = previous local day as `%-d %B %Y`, e.g. `9 December 2026`).
  `text_body` = the four figures, one per line:
  `Booked yesterday: 6` / `Cancelled: 1` / `7-day average: 2.3` (`{:.1f}`) / `Scheduled today: 3`.
  `html_body` = the same four lines wrapped `<p>…</p>` with the number in `<b>`.

Job — `app/jobs/daily_update.py` (new):
- `DAILY_UPDATE_JOB = "daily_update"`.
- `@dataclass(frozen=True) DailyUpdateRun`: `period: str`, `outcome: "sent" | "skipped"`,
  `booked_yesterday`, `cancelled`, `seven_day_average`, `scheduled_today`.
- `run(database_url, now_utc) -> DailyUpdateRun | None` — `new_trace()`; load the settings row
  (return `None`, logging a skip, when absent); `take_lock` (return `None`, logged "skipped:
  already running", when busy); `build_summary`; return skipped when `period_finished`; else
  `enqueue_daily_update`, then `record_finished(counts=…, trace_id=current_trace_id(),
  finished_at=now_utc)` and return the sent run. `__main__` reads `DATABASE_URL` from `Settings()`
  and calls `run(database_url, datetime.now(UTC))`, so `python -m app.jobs.daily_update` is the
  schedulable entry point. Invocation: a cron line / APScheduler `CronTrigger(hour=7,
  timezone=<business timezone>)` in the one background worker process (overview) calls it at 07:00
  local; the job is idempotent per period, so an over-eager trigger never double-sends.

## Files to change
- `migrations/versions/0006_job_runs.py` — new; `job_runs` table + `UNIQUE(job, period)`.
- `app/repository/tables.py` — add the `job_runs` `sa.Table` (platform infra, like `outbox`).
- `app/repository/job_runs.py` — new; `take_lock`, `period_finished`, `record_finished`.
- `app/repository/daily_update.py` — new; the three counting functions.
- `app/service/times.py` — add `local_day_window` (DST-correct local-day boundary).
- `app/service/daily_update.py` — new; `DailyUpdateSummary`, `build_summary`, `enqueue_daily_update`,
  `EMAIL_CHANNEL`.
- `app/mapping/email_service.py` — add `DailyUpdateEmail`, `to_daily_update_email`.
- `app/jobs/daily_update.py` — new; `run` + `__main__` entry point.

## Size
Files: 9 (8 code, 1 test)
Diff lines: ~420

## Steps
```yaml
- id: S1
  title: job_runs table and the counting queries
  depends_on: []
  files: [migrations/versions/0006_job_runs.py, app/repository/tables.py, app/repository/job_runs.py, app/repository/daily_update.py]
  done_when: >-
    alembic upgrade head creates job_runs; take_lock/period_finished/record_finished behave (unique
    (job, period) rejects a double record); the three counting queries return the right counts for
    seeded appointments against the migrated Postgres.
- id: S2
  title: Summary, local-day boundary, mapping and enqueue
  depends_on: [S1]
  files: [app/service/times.py, app/service/daily_update.py, app/mapping/email_service.py]
  done_when: >-
    local_day_window maps 23:59/00:01 local to the expected UTC days (AC2 boundary);
    build_summary returns booked/cancelled/7-day-average/scheduled-today; to_daily_update_email
    produces the exact subject and bodies; enqueue_daily_update writes one outbox row with
    channel=email, idempotency_key daily_update:<period>, max_attempts=3 and the daily_update payload.
- id: S3
  title: The daily-update job
  depends_on: [S2]
  files: [app/jobs/daily_update.py]
  done_when: >-
    run(database_url, fixed now) enqueues once for the previous local day, returns the counts,
    records job_runs, skips a repeated period, and `python -m app.jobs.daily_update` runs against
    DATABASE_URL (tests call run() directly with a fixed now; none waits for a scheduler).
```

## Acceptance criteria
- **UC-003.AC1** — given 6 appointments created through the portal yesterday, 1 since cancelled,
  at 07:00 local one email shows 6 booked yesterday, 1 cancelled, the 7-day average and the number
  scheduled for today.
- **UC-003.AC2** — a booking created 23:59 local Monday and one 00:01 Tuesday: Tuesday's update
  counts 1 (Monday's), Wednesday's counts the 00:01 booking.
- **UC-003.AC3 (this story's part)** — an empty day still sends 0; a failing send is retried 3
  times within 1 hour then logged `Failed` in `email_log`. The operator-alert tail of AC3 is
  S-019's.

## Test plan
- **UC-003.AC1** — `tests/test_daily_update.py` seeds 6 yesterday-created rows (1 `Cancelled`,
  earlier-day rows for the average, plus a `Booked` appointment starting today), calls
  `run(database_url, <07:05 local Tuesday in UTC>)` and asserts one outbox row: `type=daily_update`,
  `recipient=owner_notification_email`, `max_attempts=3`, and `email.text_body` shows
  `Booked yesterday: 6`, `Cancelled: 1`, `Scheduled today: <n>` and the `7-day average`
  (`@pytest.mark.req("UC-003.AC1")`).
- **UC-003.AC2** — `tests/test_daily_update.py`: `local_day_window` boundary assertions (23:59 /
  00:01 local land in the right UTC days) plus two `build_summary` runs showing Monday's booking
  counted Tuesday and the 00:01 booking counted Wednesday (`@pytest.mark.req("UC-003.AC2")`). A
  DST edge case (America/New_York) pins the 23 h / 25 h day windows.
- **UC-003.AC3 (part)** — zero seeded appointments → still enqueues with three 0 figures; the
  outbox row's `RetryPolicy(max_attempts=3)` is the 3-attempts-within-1-hour contract (attempt-N
  failure → `email_log` `Failed` is already proven by `test_email_service.py`/outbox tests).
  `test_email_mapping.py` adds `to_daily_update_email` byte-for-byte content. Idempotency: two
  `run` calls with the same `now` leave exactly one outbox row and one `job_runs` row.
- **Tooling** — `ruff`, `ruff format --check`, `lint-imports`, `spec_check`, `pytest` pass; only
  `repository` imports SQLAlchemy and only `integrations` imports httpx; the channel pin
  (`service.daily_update.EMAIL_CHANNEL == integrations.email_service.EMAIL_CHANNEL`) holds.

## Risks and assumptions
- **Email wording is new copy** — the specs give the four figures, not the subject/body text; the
  strings above are the interface, rewordable by the PO (issue-42 precedent). No spec edit, so
  the mapping is pinned only by tests.
- **"7-day average"** — assumed the previous 7 calendar days of created counts (cancelled
  included, per R-RULE-11), rounded to 1 decimal. **"Scheduled today"** — assumed `Booked`
  appointments whose `start_time` is today (cancelled ones are no longer scheduled).
- **Retry count** — `email-service.md`/R-INT-14 say "3 times within 1 hour" → `max_attempts=3`
  (3 attempts total); R-USE-19's looser "retried 3 times" is read the same way. Adjust the
  `RetryPolicy` if the PO means 3 retries *after* the first attempt.
- **No scheduler exists yet** — the story ships `run` + the `__main__` entry and states the
  cron/APScheduler wiring; S-019's missed-day alert reads `job_runs`. The advisory lock is safe
  under the overview's single-worker assumption until the shared scheduler is wired.
- **Single-period runs** — each run processes only the previous local day (no multi-day catch-up
  re-send); a longer outage leaves a `job_runs` gap S-019 alerts on, rather than back-filling
  stale emails.
- **S-010 (PR #71) not merged here** — no booking-service code is touched; the story counts
  `appointments` rows directly.

Status chosen: ready.