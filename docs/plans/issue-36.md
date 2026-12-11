Status: ready

Use case: none
Criteria: none
Pattern: X4
Spec impact: none

## Summary
Add the daily retention/anonymisation job (X4, ADR-002): anonymise appointments 12 months
after `start_time` (name/email → `"[removed]"`, phone/note → `NULL`), delete `email_log`
rows after 90 days, `audit_log` after 12 months, and — design-v3/CR-4 — sent/failed
`outbox` rows after 90 days (pending kept). The anonymisation transform is defined once in
the repository, so UC-007's privacy delete (S-023) reuses it and cannot drift. Depends on
S-003 (persistence) and S-004 (the outbox rule reads `outbox.status`/`created_at`); no
migration is added.

## Interfaces

Repository `app/repository/retention.py` (only `app.repository` imports SQLAlchemy):

```python
REMOVED: str = "[removed]"          # fixed anonymisation marker (X4)

@dataclass(frozen=True)
class RetentionRule:
    table: str                       # table name in app.repository.tables.metadata
    kind: str                        # "anonymise" | "delete"
    date_column: str                 # column the retention period is measured from
    period: timedelta                # timedelta(days=90) or timedelta(days=365)
    eligible_statuses: tuple[str, ...] = ()       # delete these only (empty = all rows)
    set_columns: Mapping[str, str | None] | None = None   # anonymise: column -> marker | None
    guard_column: str | None = None  # anonymise idempotency guard (the non-null marker column)

RETENTION_RULES: tuple[RetentionRule, ...]        # the 4 rules below, in table order

def apply_rule(database_url: str, rule: RetentionRule, now: datetime) -> int
def anonymise_appointments(database_url: str, *, references: Sequence[str]) -> int
```

`RETENTION_RULES` mirrors `persistence.yaml`'s four retention lines:
- `appointments` — anonymise, `date_column="start_time"`, `period=timedelta(days=365)`,
  `set_columns={"customer_name": REMOVED, "customer_email": REMOVED, "customer_phone": None, "note": None}`,
  `guard_column="customer_email"`.
- `email_log` — delete, `date_column="scheduled_time"`, `period=timedelta(days=90)`.
- `audit_log` — delete, `date_column="occurred_at"`, `period=timedelta(days=365)`.
- `outbox` — delete, `date_column="created_at"`, `period=timedelta(days=90)`,
  `eligible_statuses=("sent", "failed")`.

`apply_rule` resolves the table by `rule.table` from `app.repository.tables.metadata`, runs
one statement in its own committed transaction, and returns the affected-row count:
- delete → `DELETE FROM t WHERE date_column < now - period` (plus `AND status IN
  eligible_statuses` when set).
- anonymise → `UPDATE t SET set_columns WHERE date_column < now - period AND guard_column <>
  "[removed]"` — the guard makes a repeat run a no-op (`customer_email` is `NOT NULL` until
  anonymised, then equals the marker).

`anonymise_appointments` is the shared UC-007 (S-023) routine: it anonymises exactly the
given `references` with the **same** `set_columns` taken from the appointments rule (so the
two paths cannot drift), again guarding on `customer_email <> "[removed]"`, and returns the
count of rows actually anonymised.

Jobs `app/jobs/retention.py`:

```python
@dataclass(frozen=True)
class RetentionRun:
    appointments_anonymised: int = 0
    email_log_deleted: int = 0
    audit_log_deleted: int = 0
    outbox_deleted: int = 0

def run(database_url: str, now: datetime) -> RetentionRun
```

`run` starts its own trace (`observability.new_trace()`), iterates `RETENTION_RULES`, calls
`apply_rule` per rule and maps each rule's `table` to the matching `RetentionRun` field,
logs one `info` job line (layer `jobs`, per-table counts, no customer PII), and returns the
counts. Tests call `run` directly with a fixed `now` (P7); nothing waits on a scheduler.

## Files to change
- `app/repository/retention.py` — `REMOVED`, `RetentionRule`, `RETENTION_RULES`,
  `apply_rule`, `anonymise_appointments` (shared with S-023).
- `app/jobs/retention.py` — `RetentionRun` and `run` (per-run trace, per-rule dispatch
  over `RETENTION_RULES`, count logging).
- `tests/test_retention.py` — rule-table agreement, per-rule behaviour, outbox rule,
  shared routine, idempotency, run counts.

## Size
Files: 3
Diff lines: ~200

## Steps
```yaml
- id: S1
  title: Retention rules and repository functions
  depends_on: []
  files: [app/repository/retention.py]
  done_when: tests/test_retention.py passes the agreement, apply_rule and
    anonymise_appointments tests — the four rules match persistence.yaml, the
    anonymise/delete predicates behave, the outbox status filter keeps pending, and the
    shared transform anonymises references identically to the 12-month rule.
- id: S2
  title: Daily retention job
  depends_on: [S1]
  files: [app/jobs/retention.py]
  done_when: tests/test_retention.py passes the run tests — per-table counts are returned,
    a run starts its own trace, and a second run at the same now affects zero rows.
```

## Acceptance criteria
1. **R-SRC-1 (appointments, X4)** — appointments whose `start_time` is over 12 months ago
   have `customer_name` and `customer_email` set to `"[removed]"` and `customer_phone` and
   `note` set `NULL`; `reference`, times and `status` are unchanged, and younger
   appointments are untouched.
2. **R-SRC-3 (email_log, X4)** — `email_log` rows with `scheduled_time` over 90 days ago
   are deleted; younger rows remain.
3. **R-SEC-6 (audit_log, X4)** — `audit_log` rows with `occurred_at` over 12 months ago
   are deleted; younger rows remain.
4. **persistence/outbox (CR-4)** — sent and failed `outbox` rows with `created_at` over 90
   days ago are deleted; pending rows of any age are kept.
5. **X4 (shared routine, no drift; S-023's privacy delete reuses it)** — `anonymise_appointments(references=...)`
   and the appointments retention rule apply the same single `set_columns` transform, and
   already-anonymised rows (`customer_email = "[removed]"`) are not counted again.
6. **X4/P7 idempotency** — running the job twice at the same `now` affects no rows the
   second time; a run after a missed day catches up everything past the date (no per-period
   bookkeeping).
7. **ADR-002/X1** — each run starts its own trace and logs one JSON line with per-table
   counts and no customer PII; the retention rules in code agree with the four retention
   lines in `persistence.yaml`, and the layering checks pass (`app.jobs` imports only
   `app.repository`, no sqlalchemy/httpx/fastapi).

## Test plan
Tag tests only with `X4`, `P7` or `ADR-002`: spec_check rejects `R-…` and `CR-…` ids, and no
UC-007 criterion is delivered here. All in `tests/test_retention.py`, using the `applied_migrations` fixture and calling the
repository functions / `run` with a fixed `now`:
- AC1 — `test_appointments_anonymised_after_12_months`,
  `test_appointments_within_12_months_untouched` (`@pytest.mark.req("X4")`).
- AC2 — `test_email_log_deleted_after_90_days` (`@pytest.mark.req("X4")`).
- AC3 — `test_audit_log_deleted_after_12_months` (`@pytest.mark.req("X4")`).
- AC4 — `test_outbox_sent_and_failed_deleted_pending_kept` (`@pytest.mark.req("X4")`).
- AC5 — `test_anonymise_by_reference_shares_transform`,
  `test_already_anonymised_not_recounted` (`@pytest.mark.req("X4")`).
- AC6 — `test_rerun_at_same_now_is_idempotent` (`@pytest.mark.req("X4")`,
  `@pytest.mark.req("P7")`).
- AC7 — `test_retention_rules_agree_with_persistence_yaml` (loads `persistence.yaml`,
  asserts the `tables` + `platform_tables` retention entries equal `RETENTION_RULES`'s
  table/kind/period), `test_run_starts_own_trace` (`@pytest.mark.req("ADR-002")`).
- Layering/tooling exercised by CI (`ruff`, `lint-imports`, `spec_check`, `pytest -q`).

## Risks and assumptions
- **Dependency:** S-021 needs S-003 and S-004 (the outbox rule reads `outbox.status` and
  `outbox.created_at`); `specs/plan.yaml` currently lists `depends_on: [S-003]` and the
  orchestration layer should update it to `[S-003, S-004]`. No new migration is needed
  (all four tables exist from migrations 0001/0002); any future one starts at 0006 per the
  S-010 note.
- **"12 months" = `timedelta(days=365)`** at day granularity, applied to `start_time` (the
  appointment date); the ≤1-day leap-year rounding is immaterial here. Email-log retention
  is measured from `scheduled_time` (NOT NULL on every row) rather than `sent_time` (NULL
  on failed rows), so failed rows are also cleaned.
- **Nothing schedules portal jobs yet:** the reminder/daily/outbox jobs are plain
  `run(database_url, now)` functions the overview's single scheduler process invokes. This
  story adds `app/jobs/retention.py:run` as the daily retention body (day-granular periods,
  "past the date" predicates are self-catching-up); wiring that scheduler process is a
  shared deployment concern, and no APScheduler/cron dependency is added (no new packages).
- **P7's advisory lock / `job_runs` table is draft and built nowhere** (the outbox `run`
  has neither); retention idempotency comes from the bounded WHERE plus the
  `customer_email <> "[removed]"` guard, matching the outbox precedent and keeping the
  story small.
- `"[removed]"` is a reserved marker that can never collide with a real customer email.
- No `.importlinter` change: `app.jobs` already depends on `app.repository` (outbox
  precedent) and the new modules import no `sqlalchemy`/`httpx`/`fastapi`.

Status chosen: ready.