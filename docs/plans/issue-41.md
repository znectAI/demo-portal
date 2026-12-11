Status: ready

Use case: UC-003
Criteria: UC-003.AC1, UC-003.AC2
Pattern: P7
Spec impact: none

## Summary
Build the 07:00-local daily-update job: count appointments created during the previous local
calendar day (cancelled counted separately), the 7-day average and today's count, and email the
summary to `settings.owner_notification_email` — still sending 0 on an empty day. The email is
sent immediately (not just queued) and retries 3 times through the outbox then fails to
`email_log`; the operator-alert tail of AC3 stays with S-019.

## Interfaces
All new public functions; tests are written against these before the code exists.

`app/service/daily_update.py`
```python
@dataclass(frozen=True)
class DailySummary:
    period_start: datetime    # previous local day 00:00 (UTC)
    period_end: datetime      # today's local 00:00 (UTC)
    booked: int               # created_at in [period_start, period_end), any status
    cancelled: int            # subset of those with status == Cancelled
    seven_day_average: float  # created in the 7 local days ending at period_end, / 7
    scheduled_today: int      # Booked rows with start_time in today's local day

def local_day_bounds(now: datetime, timezone: str) -> tuple[datetime, datetime, datetime]:
    """(previous_day_start, today_start, tomorrow_start) as aware UTC, DST-correct."""
def summarize(database_url: str, now: datetime, timezone: str) -> DailySummary: ...
```

`app/repository/appointments.py` (added; `Connection` in, no auto-commit)
```python
def count_created_between(conn, since, until) -> int: ...          # any status
def count_created_cancelled_between(conn, since, until) -> int: ... # status=Cancelled
def count_scheduled_between(conn, since, until) -> int: ...         # Booked start_time
```

`app/repository/jobs.py`
```python
@contextmanager
def try_advisory_lock(database_url: str, job_name: str) -> Iterator[bool]:
    # pg_try_advisory_lock(hashtext(job_name)) on a dedicated connection; pg_advisory_unlock
    # in a finally, so the lock frees on success AND on failure (never left pooled).
```

`app/mapping/email_service.py` (added)
```python
@dataclass(frozen=True)
class DailyUpdateEmail:
    to: str; subject: str; text_body: str; html_body: str

def to_daily_update_email(*, owner_email: str, date_label: str, booked: int,
                          cancelled: int, seven_day_average: float,
                          scheduled_today: int) -> DailyUpdateEmail: ...
    # subject f"Daily booking update — {date_label}"; plain + HTML English bodies show booked,
    # cancelled, one-decimal average and scheduled_today; date_label = previous local day "%A %-d %B".
```

`app/jobs/daily_update.py`
```python
@dataclass(frozen=True)
class DailyUpdateResult:
    skipped: bool; booked: int; cancelled: int
    seven_day_average: float; scheduled_today: int; outbox_id: int | None

def run(database_url: str, now: datetime) -> DailyUpdateResult: ...
def main(argv: list[str] | None = None) -> int: ...
```

`run` flow: `new_trace()` → advisory lock (skip+log when not acquired) → load the settings row
(raise existing `SettingsNotFound` if unseeded) → `summarize(...)` → map the email → insert one
outbox row in a transaction:
`channel="email"`, `idempotency_key=f"daily-update:{summary.period_end.isoformat()}"`,
`payload={"type":"daily_update","appointment_reference":None,"recipient":<owner email>,
"scheduled_time":<now UTC iso>,"email":asdict(...)}`, `retry=RetryPolicy(max_attempts=4)`
(one send + 3 retries, base 60 s → well within the hour) — then
`send_now(database_url, now, [outbox_id])` so the email is actually dispatched, as the booking
route does. Log one JSON info line per run (`layer="jobs"`, `event="job"`, `job="daily_update"`,
counts). `main` reads `Settings()`, registers `EmailServiceSender` under `EMAIL_CHANNEL` (what
only `app.main` does today) and calls `run`, so `python -m app.jobs.daily_update` is standalone.

## Files to change
- `app/repository/appointments.py` — three count functions above (edit).
- `app/service/daily_update.py` — `local_day_bounds`, `DailySummary`, `summarize` (new).
- `app/mapping/email_service.py` — `DailyUpdateEmail` + `to_daily_update_email` (edit).
- `app/repository/jobs.py` — `try_advisory_lock` context manager (new).
- `app/jobs/daily_update.py` — `DailyUpdateResult`, `run`, `main` (new).
- `tests/test_daily_update.py` — AC1, AC2, empty-day, retry-failed, lock tests (new).

No migration: the job reads `appointments`/`settings` and reuses `email_log`/`outbox`.

## Size
Files: 6
Diff lines: ~430

## Steps
```yaml
- id: S1
  title: Counting service and repository queries
  depends_on: []
  files: [app/repository/appointments.py, app/service/daily_update.py]
  done_when: service-level tests call summarize with seeded appointments and assert the
    counts and DST-correct local-day boundaries
- id: S2
  title: Daily-update email mapping
  depends_on: [S1]
  files: [app/mapping/email_service.py]
  done_when: a mapping test asserts to_daily_update_email shows booked/cancelled/average/today
- id: S3
  title: Advisory lock
  depends_on: []
  files: [app/repository/jobs.py]
  done_when: a lock test shows a second concurrent run skips and the lock is released on failure
- id: S4
  title: Job orchestration and standalone entry point
  depends_on: [S1, S2, S3]
  files: [app/jobs/daily_update.py]
  done_when: AC1 and AC2 prove the end-to-end run() sends the email; the empty-day,
    retry-then-failed and skip tests pass
```

## Acceptance criteria
1. **UC-003.AC1** — Given 6 appointments were created through the portal yesterday and 1 of
   them has since been cancelled, when it is 07:00 local time, by 07:15 the owner receives one
   email showing 6 booked yesterday, 1 cancelled, the 7-day average, and the number of
   appointments scheduled for today. ← R-AC-20
2. **UC-003.AC2** — Given one booking created at 23:59 local time on Monday for an appointment
   next week, and one created at 00:01 on Tuesday, when Tuesday's update is sent, it counts 1
   (the Monday booking), and Wednesday's update counts the 00:01 booking. ← R-AC-21

## Test plan
- `@pytest.mark.req("UC-003.AC1")`: seed settings (timezone + `owner_notification_email`),
  6 yesterday-created appointments (5 Booked, 1 Cancelled), a known 7-day history and N
  scheduled today. Register a `EmailServiceSender` on `httpx.MockTransport` (as
  `tests/test_booking_api.py` does), call `daily_update.run(database_url, 07:00 local)` and
  assert exactly one captured POST whose body/`email_log` row (type `daily_update`, recipient =
  owner, status `Sent`) shows booked=6, cancelled=1, the average and today's count.
- `@pytest.mark.req("UC-003.AC2")`: seed a booking `created_at` 23:59 Monday local and one
  00:01 Tuesday local (instants built with `local_to_utc`, so DST-safe). Run for Tuesday and
  Wednesday; each run's email shows booked=1, proving the local-day split.
- Empty day: with no appointments, `run` still sends one email with booked=0.
- Retry-then-failed: with a failing sender, `run` + three `outbox.run(...)` drains at advancing
  `now` leave the row `failed` and `email_log` at status `Failed`, attempts=4 (one send + 3
  retries, all within the hour via the 60 s base backoff).
- Lock: pre-holding `try_advisory_lock("daily_update")` makes `run` return `skipped=True`; a
  second sequential `run` after the first returns proceeds (lock released).

## Risks and assumptions
- **Scheduling (per the issue note):** nothing schedules jobs yet. This story ships `run` (tested
  with a fixed `now`) plus the `python -m app.jobs.daily_update` one-shot entry; the cron/
  APScheduler process that fires `run` at 07:00 business-local is wired later. A manual re-run
  for the same day re-sends (no `job_runs` record — P7 idempotency-per-period is deferred to the
  scheduler story); the advisory lock guards only concurrency.
- `scheduled_today` counts Booked rows whose `start_time` falls in today's local day (a
  cancelled slot is free). The email's exact wording is implementation detail: AC1's test
  asserts the four numbers appear in English plain + HTML bodies (UC-003's Data section and
  R-RULE-11 already decide the content, so no spec change).
- `max_attempts=4` implements "3 retries"; the dispatcher treats `max_attempts` as the total
  attempt count before the terminal `failed` transition.

Chosen status: ready.