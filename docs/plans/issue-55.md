Status: ready

Use case: UC-002
Criteria: UC-002.AC1, UC-002.AC2, UC-002.AC3, UC-002.AC4, UC-002.AC5
Pattern: P7
Spec impact: none

## Summary

Build the one-minute reminder job (a P7 scheduled job): claim each due reminder atomically, send one
reminder email (date, time, business address and phone) through the outbox and mark it Sent, skip one
already past at booking (Skipped), retry every 2 minutes until the appointment start then Failed, and
never double send. Cancelled appointments are skipped by `status` (set by S-016). No spec change: UC-002,
`consumers/email-service.md` and the canonical model already describe this; the reminder template is plain
code, like the daily-update and alert templates that also have no dedicated consumer example.

## Interfaces

`app/mapping/email_service.py`
- `@dataclass(frozen=True) ReminderEmail`: `to: str`, `subject: str`, `text_body: str`, `html_body: str`.
- `to_reminder_email(*, appointment: Appointment, timezone: str, business_phone: str,
  business_address: str) -> ReminderEmail` — recipient `appointment.customer_email`; the bodies render
  the start in `timezone` (the same `%A %-d %B at %H:%M` shape as the confirmation) and include the
  business address, the business phone and the reference.

`app/repository/appointments.py`
- `claim_due_reminders(conn, now: datetime, limit: int) -> list[Appointment]` — `SELECT … WHERE
  status='Booked' AND reminder_status='Pending' AND reminder_choice <> 'none' AND
  (start_time - CASE reminder_choice WHEN '15_min' THEN interval '15 minutes' WHEN '1_hour' THEN
  interval '1 hour' WHEN '24_hours' THEN interval '24 hours' END) <= now AND start_time > now
  … FOR UPDATE SKIP LOCKED`, ordered by due time ascending, limited, mapped via `appointment_from_row`.
  The `FOR UPDATE SKIP LOCKED` is the atomic claim.
- `mark_reminder_status(conn, reference: str, status: ReminderStatus) -> None` — `UPDATE … SET
  reminder_status` for one reference (caller's transaction).
- `fail_expired_reminders(conn, now: datetime) -> int` — bulk `UPDATE … SET reminder_status='Failed'`
  for Booked + Pending + `reminder_choice <> 'none'` rows with `start_time <= now` (window closed before
  a first send); returns the count.

`app/repository/email_log.py`
- `record_skipped(conn, *, type: EmailLogType, appointment_reference: str, recipient: str,
  scheduled_time: datetime, trace_id: str, now: datetime) -> int` — `INSERT` one `email_log` row with
  `status='Skipped'`, `attempts=0`, `sent_time=NULL`, in the caller's transaction; returns its id.

`app/jobs/reminder.py` (new)
- `@dataclass(frozen=True) ReminderRun`: `sent: int = 0`, `skipped: int = 0`, `failed: int = 0`.
- `run(database_url: str, now: datetime) -> ReminderRun` — `new_trace()`; advisory lock `"reminder"`
  (P7); busy → log "skipped", return all-zero `ReminderRun()`. Else `get_settings` (raises
  `SettingsNotFound` when unseeded), claim due reminders in one transaction and, per item: if
  `reminder_due_time < created_at` → `mark_reminder_status(Skipped)` + `record_skipped` (same transaction,
  `scheduled_time = reminder_due_time`); otherwise enqueue via
  `outbox.insert(channel=EMAIL_CHANNEL, idempotency_key=f"reminder:{reference}",…, retry=…)` and
  `mark_reminder_status(Sent)` in the same transaction. After commit `send_now` the new ids, then
  `fail_expired_reminders` in its own transaction, log one `info` line and return the counts.
- Retry helper: `RetryPolicy(max_attempts=max(1, ceil((start_time − now)/120) + 1),
  base_delay_seconds=120, cap_delay_seconds=120)` — a flat 2-minute interval whose budget runs out
  at/after the appointment start, so the outbox marks the row `failed` exactly then.

`app/jobs/scheduler.py`
- Append `Job("reminder", reminder.run, interval=timedelta(minutes=1))` to `REGISTERED_JOBS` (NFR-4:
  due within 2 minutes of the reminder time).

## Files to change

- `app/mapping/email_service.py` — `ReminderEmail` and `to_reminder_email`.
- `app/repository/appointments.py` — `claim_due_reminders`, `mark_reminder_status`, `fail_expired_reminders`.
- `app/repository/email_log.py` — `record_skipped`.
- `app/jobs/reminder.py` — new: `ReminderRun`, `run`, retry helper, `main` standalone entry.
- `app/jobs/scheduler.py` — register the 1-minute job.

Test files (no step): `tests/test_reminder_mapping.py` (new), `tests/test_reminder_job.py` (new),
`tests/test_repository_appointments.py` (extend), `tests/test_scheduler.py` (extend).

## Size

Files: 9 (5 source + 4 test) · Diff lines: ~460

## Steps

```yaml
- id: S1
  title: Reminder email template
  depends_on: []
  files: [app/mapping/email_service.py]
  done_when: to_reminder_email returns a ReminderEmail whose bodies contain the date, time (business
    timezone), business address, phone and reference; tests/test_reminder_mapping.py passes.
- id: S2
  title: Reminder claim and status repository
  depends_on: []
  files: [app/repository/appointments.py, app/repository/email_log.py]
  done_when: claim_due_reminders returns (and locks, SKIP LOCKED) only due Booked Pending non-none rows
    with start_time > now; a concurrent FOR UPDATE cannot claim the same row; mark_reminder_status flips
    one row; fail_expired_reminders marks past-start Pending rows Failed and returns the count;
    record_skipped inserts a Skipped row in the caller's transaction — against Postgres.
- id: S3
  title: Reminder job and scheduler registration
  depends_on: [S1, S2]
  files: [app/jobs/reminder.py, app/jobs/scheduler.py]
  done_when: run sends one reminder (Sent) / skips past-at-booking (Skipped) / fails expired, under the
    "reminder" advisory lock, dispatching via send_now with the 2-minute retry policy;
    REGISTERED_JOBS gains ("reminder", 1 min); tests/test_reminder_job.py and the extended
    tests/test_scheduler.py pass.
```

## Acceptance criteria

1. **UC-002.AC1** — a 10:00 appointment with the default 15-minute reminder, at 09:45: exactly one
   reminder email is sent (by 09:47), shows date, time, business address and phone, and is logged `Sent`.
2. **UC-002.AC2** — 1-hour and 24-hour reminders go out at start−1h and start−24h (each within 2 minutes);
   a "no reminder" choice sends nothing.
3. **UC-002.AC3** — a booking made 3 hours before the appointment with a 24-hour reminder sends nothing;
   the email log shows the reminder `Skipped` (and the appointment's `reminder_status` becomes `Skipped`).
4. **UC-002.AC4** — a Cancelled appointment (event deleted via S-016) gets no reminder at its due time.
5. **UC-002.AC5** — when the email service fails, the reminder retries every 2 minutes until the
   appointment start then is logged `Failed`; a scheduler restart mid-send still delivers at most one.

## Test plan

- `tests/test_reminder_mapping.py::test_reminder_email_shows_date_time_address_phone`
  (`@pytest.mark.req("UC-002.AC1")`): `to_reminder_email` renders the local date/time (not UTC) and
  contains address, phone and reference in both bodies.
- `tests/test_reminder_job.py::test_ac1_default_reminder_sent_once_and_logged`
  (`@pytest.mark.req("UC-002.AC1")`): seed settings + a Booked 10:00 default-reminder appointment, register
  a capturing `EmailServiceSender` (MockTransport), `reminder.run(now=09:45)`; exactly one POST whose body
  carries date/time/address/phone, one `email_log` `reminder` row `Sent`, `reminder_status=Sent`.
- `tests/test_reminder_job.py::test_ac2_one_hour_and_24_hour_and_none` (`@pytest.mark.req("UC-002.AC2")`):
  three appointments (−1h/−24h/none); `run` at each due time sends the first two and nothing for `none`
  (no outbox row, no log, `reminder_status` still `Pending`).
- `tests/test_reminder_job.py::test_ac3_past_at_booking_is_skipped` (`@pytest.mark.req("UC-002.AC3")`):
  a 24-hour appointment created 3 hours before start; `run` sends nothing, `email_log` `reminder` `Skipped`,
  `reminder_status=Skipped`.
- `tests/test_reminder_job.py::test_ac4_cancelled_appointment_gets_no_reminder`
  (`@pytest.mark.req("UC-002.AC4")`): a `Cancelled` appointment due now; `run` sends nothing, changes nothing.
- `tests/test_reminder_job.py::test_ac5_retries_every_two_minutes_then_failed`
  (`@pytest.mark.req("UC-002.AC5")`): failing sender; `run(due)` enqueues one row (`reminder:{ref}`,
  `reminder_status=Sent`); drain `outbox.run` at `due+120s`, `due+240s`, … — `pending` while `now < start`,
  `failed` at/after start, `email_log` `Failed` with the attempt count.
- `tests/test_reminder_job.py::test_ac5_restart_mid_send_sends_at_most_one`
  (`@pytest.mark.req("UC-002.AC5")`): after a first failing `run(due)`, a second `run(due+60s)` (a restart)
  enqueues no second row and no second email; one outbox row / one log row total.
- `tests/test_reminder_job.py::test_run_skips_when_lock_held` (`@pytest.mark.req("P7")`): with the
  `"reminder"` advisory lock held, `run` returns an all-zero `ReminderRun` and sends nothing.
- `tests/test_repository_appointments.py` (extend, plain): claim filters (Booked/Pending/non-none/
  `start_time > now`), `FOR UPDATE SKIP LOCKED` under an open transaction, `mark_reminder_status`, and
  `fail_expired_reminders` counts/flips past-start Pending rows only.
- `tests/test_scheduler.py::test_ac4_registered_jobs_names_and_schedules` (extend): the job list gains
  `"reminder"` at `interval=timedelta(minutes=1)` (`@pytest.mark.req("P7")`).

## Risks and assumptions

- **`reminder_status` is terminal at claim, before the first send attempt.** The job sets `Sent` in the
  same transaction that enqueues the outbox row, so the status is the at-most-once gate and the actual
  delivery/retry/failure outcome lives in `email_log` (already maintained by the email sender). The
  `Failed` `reminder_status` value is therefore exercised only by `fail_expired_reminders` (window closed
  before a first send), not by retry exhaustion. This is the trade-off that keeps the change off the
  generic outbox mechanism; no AC observes the post-retry `reminder_status`.
- **"Every 2 minutes until the start" is the outbox's fixed 2-minute backoff with a computed budget.**
  `base_delay_seconds = cap_delay_seconds = 120` makes the backoff a flat 2 minutes; `max_attempts` is
  derived from `start_time − now` so the final failure occurs at/after the appointment start. The exact
  boundary is `ceil((start − now)/120) + 1` attempts; the test asserts the observable "pending before
  start, failed at/after start", not an exact attempt count.
- **A reminder whose appointment starts while the scheduler is down is Failed, never sent.**
  `claim_due_reminders` excludes `start_time <= now`, and `fail_expired_reminders` then flips those rows
  to `Failed` so no reminder is sent after the slot has begun (and nothing is left stuck `Pending`).
- **Derived due time computed twice, must agree.** The SQL `CASE` (claim query) and
  `appointment_from_row`'s `_reminder_due_time` both subtract fixed 15/60/1440-minute offsets from the
  UTC `start_time`; the plan relies on their equality (same offsets).
- **No settings row → job fails like the daily update.** `get_settings` raises `SettingsNotFound`, which
  the scheduler's `_run_job` logs and isolates (P7) without stopping other jobs.
- **No migration, config, spec or `.importlinter` change.** Reuses `email_log`, `outbox`, `settings`,
  the existing `EmailLogType.REMINDER`/`ReminderStatus` enums and the jobs→service/repository/mapping
  layering already permitted.

Status chosen: ready.