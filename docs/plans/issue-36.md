Status: ready

Use case: none
Criteria: none
Pattern: X4, P7
Spec impact: none

## Summary
Build the three retention jobs from ADR-002 and `persistence.yaml` as one P7 job
(`app/jobs/retention.py`) driven by a rule table in `app/repository/retention.py` (X4):
anonymise appointments 12 months after the appointment date (`customer_name`,
`customer_email` → `"[removed]"`, `customer_phone`, `note` → `NULL`), delete `email_log`
rows after 90 days and `audit_log` rows after 12 months. The anonymisation routine is a
single shared repository function that S-023's privacy delete reuses, so the two cannot
drift. No scheduler exists in the repo yet, so this story ships only the job **function**,
callable daily by the future scheduler process and tested directly; no migration is needed.

## Interfaces
No HTTP endpoints. Two modules (only `app.repository` imports SQLAlchemy; `app.jobs`
imports `app.repository` and `app.observability`, matching the existing outbox job).

Repository — `app/repository/retention.py`:
- `REMOVED = "[removed]"` — the X4 anonymisation marker; the single source of truth shared
  with S-023's privacy erase.
- `@dataclass(frozen=True) class RetentionRule` — `disposition: str` (`"anonymise"` or
  `"delete"`), `period: str` (`"90 days"` or `"12 months"`), `since: str` (the timestamptz
  column the period measures from).
- `RETENTION_RULES: dict[str, RetentionRule]` keyed by table name: `appointments`
  (`anonymise`, `12 months`, `start_time`), `email_log` (`delete`, `90 days`,
  `scheduled_time`), `audit_log` (`delete`, `12 months`, `occurred_at`).
- `cutoff(now: datetime, period: str) -> datetime` — `"90 days"` → `now - timedelta(days=90)`;
  `"12 months"` → the same day-of-month one calendar year earlier, clamped to the target
  month's last day (stdlib only); `ValueError` on an unknown period.
- `anonymise_appointments(database_url: str, references: Sequence[str]) -> int` — the shared
  routine: overwrite `customer_name` and `customer_email` with `REMOVED` and set
  `customer_phone` and `note` to `NULL` for exactly the given references (rows already
  anonymised are skipped), in one committed transaction; returns rows anonymised.
- `due_appointment_references(database_url: str, cutoff: datetime, limit: int) -> list[str]`
  — at most `limit` appointment references with `start_time <= cutoff` and
  `customer_email != REMOVED`, ordered by `start_time`.
- `delete_expired_email_log(database_url: str, cutoff: datetime, limit: int) -> int` — delete
  at most `limit` `email_log` rows with `scheduled_time <= cutoff`; returns rows deleted.
- `delete_expired_audit_log(database_url: str, cutoff: datetime, limit: int) -> int` — delete
  at most `limit` `audit_log` rows with `occurred_at <= cutoff`; returns rows deleted.

Job — `app/jobs/retention.py`:
- `@dataclass(frozen=True) class RetentionRun` — `appointments_anonymised: int`,
  `email_log_deleted: int`, `audit_log_deleted: int`.
- `run(database_url: str, now: datetime, *, limit: int = 1000) -> RetentionRun` — starts its
  own trace (`new_trace()`), reads `RETENTION_RULES`, computes each cutoff with `cutoff`,
  loops the three rules in batches of `limit` (stopping when a batch yields fewer than
  `limit`), and returns the totals.

## Files to change
- `app/repository/retention.py` — new: `REMOVED`, `RetentionRule`, `RETENTION_RULES`,
  `cutoff`, `anonymise_appointments`, `due_appointment_references`,
  `delete_expired_email_log`, `delete_expired_audit_log`, all against the existing tables
  (no schema change).
- `app/jobs/retention.py` — new: `RetentionRun` and `run` orchestrating the three rules.

Test file (belongs to no step): `tests/test_retention.py`.

## Size
Files: 3 (2 source + 1 test)
Diff lines: ~280

## Scheduling (how the job runs)
`run` is a plain P7 function of `now`; the repository's single lightweight scheduler process
(overview "single scheduler process" assumption) will call
`app.jobs.retention.run(settings.database_url, datetime.now(UTC))` once per day, alongside the
reminder, daily-update, calendar-poll and outbox-retry jobs. No such scheduler, lock or
`job_runs` table exists yet and this story does not add them (see Risks): until the scheduler
story lands, nothing invokes the job automatically, and tests call `run` directly with a fixed
`now`. Cutoffs are computed from stored UTC timestamps, so the daily run has no business-
timezone dependence.

## Steps
```yaml
- id: S1
  title: Retention repository (rules + shared anonymisation + deletes)
  depends_on: []
  files: [app/repository/retention.py]
  done_when: cutoff resolves "90 days"/"12 months"; anonymise_appointments overwrites only the
    four PII fields with the marker/NULL and leaves every other column unchanged; the two delete
    functions remove only rows past their cutoff, at most `limit` at a time; RETENTION_RULES
    agrees with persistence.yaml (asserted in tests/test_retention.py).
- id: S2
  title: Retention job (run)
  depends_on: [S1]
  files: [app/jobs/retention.py]
  done_when: run(database_url, now) anonymises appointments past 12 months, deletes email_log
    past 90 days and audit_log past 12 months in batches, returns RetentionRun counts, and a
    second run changes nothing (idempotent); importable without touching the repository's SQL.
```

## Acceptance criteria
1. **X4 / R-SRC-1 (appointment anonymisation)** — for an appointment whose `start_time` is
   more than 12 months before `now`, `run` sets `customer_name` and `customer_email` to
   `"[removed]"` and `customer_phone` and `note` to `NULL`; `reference`, `start_time`,
   `end_time`, `status`, `reminder_choice`, `reminder_status`, `created_at`, `google_event_id`,
   `google_sync_status` and `flagged` are unchanged; newer appointments are untouched.
2. **X4 / R-SRC-3 (email-log deletion)** — `run` deletes `email_log` rows whose
   `scheduled_time` is more than 90 days before `now`; newer rows remain.
3. **X4 / R-SEC-6 (audit-log deletion)** — `run` deletes `audit_log` rows whose `occurred_at`
   is more than 12 months before `now`; newer rows remain.
4. **Shared routine (UC-007.AC4 non-drift)** — anonymisation lives in exactly one function
   (`app.repository.retention.anonymise_appointments`) with one marker constant; a test pins the
   field mapping so S-023's delete reuses it unchanged.
5. **P7 (job shape + idempotency)** — `run(database_url, now)` is a plain function testable
   with a fixed `now`; it returns `RetentionRun` counts and re-running produces no double effect.
6. **Rules mirror + tooling** — `RETENTION_RULES` encodes the same three dispositions/periods as
   `persistence.yaml`'s `retention` lines (test asserts agreement); `ruff check .`,
   `ruff format --check .`, `lint-imports`, `spec_check` and `pytest` pass; only
   `app.repository` imports SQLAlchemy.

## Test plan
- AC1 — `tests/test_retention.py::test_run_anonymises_expired_appointments_only`
  (`@pytest.mark.req("R-SRC-1")`): an appointment >12 months old is anonymised (four fields
  changed, all other columns byte-for-byte unchanged) and one <12 months is not.
- AC2 — `::test_run_deletes_email_log_after_90_days` (`@pytest.mark.req("R-SRC-3")`): old
  rows gone, newer rows remain.
- AC3 — `::test_run_deletes_audit_log_after_12_months` (`@pytest.mark.req("R-SEC-6")`).
- AC4 — `::test_anonymise_appointments_uses_shared_marker_and_fields` (pins name/email →
  `"[removed]"`, phone/note → `NULL`) and `::test_anonymise_appointments_only_touches_given_refs`
  (a different customer's row is untouched).
- AC5 — `::test_run_returns_counts_and_is_idempotent` (`@pytest.mark.req("P7")`): second run
  returns zeroed counts and changes nothing; `::test_cutoff_12_months_clamps_month_end`
  (`@pytest.mark.req("P7")`).
- AC6 — `::test_retention_rules_agree_with_persistence_yaml` (reads `specs/architecture/
  persistence.yaml`); the layering/tooling checks are exercised by CI (`ruff`, `lint-imports`,
  `spec_check`, `pytest -q`).

## Risks and assumptions
- **Scheduler out of scope.** Nothing schedules jobs today; until the scheduler story lands the
  job is never invoked automatically. `run` is deliberately a pure `now` function so the
  scheduler only wraps it. The P7 "one run at a time" advisory lock and `job_runs` table are
  deferred to that story; the three operations are idempotent (anonymisation is guarded by the
  marker, deletes yield nothing on re-run), so an accidental double run is harmless.
- **"12 months" arithmetic.** Standard library has no month period; `cutoff` uses calendar-month
  arithmetic (same day-of-month, clamped). The sub-day boundary of "appointment date" is taken
  from the stored UTC `start_time`; a daily cadence makes that immaterial.
- **Batch select-then-update.** `due_appointment_references` + `anonymise_appointments` is two
  statements; safe under the single-scheduler assumption (assumption noted above) and correct
  even if raced, because the second write is skipped by the marker guard.
- **No migration.** Retention works on tables S-003 already created; PR #71's migrations 0004/
  0005 do not collide with this story (no new migration is added, so the "start at 0006" note
  is moot). No new routers or `config.py`/`.env.example` changes are made.
- **Marker conflicts.** A real email `"[removed]"` is impossible in the canonical model
  (`format: email`), so the marker cannot collide with real data.

I chose Status: ready.