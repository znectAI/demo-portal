Status: ready

Use case: none
Criteria: none
Pattern: P3
Spec impact: none

## Summary
Add the P-ADR-004 outbox as platform infrastructure: an `outbox` table (already carved out of
`persistence.yaml` as "platform infrastructure, not a canonical entity"), a sender registry, an
in-transaction row write, an immediate best-effort send after commit, and a P7 retry job with
exponential backoff and a stable idempotency key. Every row stores `trace_id` and the dispatcher
restores it before each send and retry (P-ADR-007/X1). The email and Google senders plug in later
(S-005, S-006); this story delivers the mechanism, not the clients.

## Interfaces

Repository — `app/repository/outbox.py` (only `app.repository` imports SQLAlchemy):

- `class OutboxStatus(StrEnum)`: `PENDING = "pending"`, `SENT = "sent"`, `FAILED = "failed"`.
- `@dataclass(frozen=True) class RetryPolicy`: `max_attempts: int` (required); `base_delay_seconds:
  int = 60`; `cap_delay_seconds: int = 1800`.
- `@dataclass(frozen=True) class OutboxRow`: `id: int`, `channel: str`, `idempotency_key: str`,
  `payload: dict[str, Any]`, `status: OutboxStatus`, `attempts: int`, `max_attempts: int`,
  `base_delay_seconds: int`, `cap_delay_seconds: int`, `next_attempt_at: datetime`,
  `created_at: datetime`, `sent_at: datetime | None`, `last_error: str | None`, `trace_id: str`.
- `insert(conn, *, channel: str, idempotency_key: str, payload: Mapping[str, Any],
  retry: RetryPolicy, now: datetime) -> int` — writes one `pending` row in the caller's open
  transaction (`created_at`/`next_attempt_at = now`, `attempts = 0`,
  `trace_id = current_trace_id()`); returns the new row id.
- `load_due(database_url: str, now: datetime, limit: int) -> list[OutboxRow]` — `pending` rows with
  `next_attempt_at <= now`, ordered by `next_attempt_at`, at most `limit`.
- `load_by_ids(database_url: str, ids: Sequence[int]) -> list[OutboxRow]` — the still-`pending` rows
  among `ids` (for the immediate send).
- `mark_sent(database_url: str, row_id: int, sent_at: datetime) -> None` — status `sent`, set
  `sent_at`, clear `last_error`.
- `mark_retry(database_url: str, row_id: int, *, attempts: int, next_attempt_at: datetime,
  last_error: str) -> None` — stays `pending`, set `attempts`/`next_attempt_at`/`last_error`.
- `mark_failed(database_url: str, row_id: int, *, last_error: str) -> None` — status `failed`.

Sender contract — `app/integrations/senders.py`:

- `class IntegrationError(Exception)`; `class TemporaryFailure(IntegrationError)` (retryable);
  `class PermanentFailure(IntegrationError)` (terminal). These are P3's names; `TemporaryFailure` ≈
  P-ADR-004's `Unavailable`, `PermanentFailure` ≈ `Rejected`.
- `class Sender(Protocol)`: `def send(self, *, payload: Mapping[str, Any], idempotency_key: str,
  trace_id: str) -> None` — deliver the payload; raise `TemporaryFailure` or `PermanentFailure`.

Dispatcher + retry job — `app/jobs/outbox.py` (imports `app.repository` and `app.integrations`,
never `sqlalchemy`/`httpx`):

- `register_sender(channel: str, sender: Sender) -> None` — wire a channel into the registry.
- `@dataclass(frozen=True) class OutboxRun`: `dispatched: int`, `sent: int`, `retried: int`,
  `failed: int`.
- `send_now(database_url: str, now: datetime, row_ids: Sequence[int]) -> None` — immediate
  best-effort dispatch of freshly-committed rows; never raises (a failure only advances the row).
- `run(database_url: str, now: datetime, *, limit: int = 100) -> OutboxRun` — the P7 retry job:
  starts its own run trace, loads due rows, dispatches each, returns the counts.

Semantics shared by `send_now` and `run`. For each row: restore `new_trace(row.trace_id)`;
resolve the sender by `channel` (unknown channel → `mark_failed`); call `sender.send(payload=…,
idempotency_key=…, trace_id=…)`. Success → `mark_sent`. `PermanentFailure` → `mark_failed`.
`TemporaryFailure` → if `attempts + 1 >= max_attempts`, `mark_failed`; else `mark_retry` with the
next `next_attempt_at = now + min(cap_delay_seconds, base_delay_seconds * 2 ** failures)`, where
`failures` is the number of failures so far. `last_error` is `mask_pii`-ed before persisting
(ADR-002). Each row's outcome is its own transaction.

## Files to change
- `app/repository/tables.py` — add the `outbox` table (PK `id` bigint identity; `channel`,
  `idempotency_key`, `status`, `trace_id` text; `attempts`, `max_attempts`, `base_delay_seconds`,
  `cap_delay_seconds` integer; `payload` jsonb; `next_attempt_at`, `created_at` timestamptz;
  `sent_at` timestamptz null; `last_error` text null) and index
  `ix_outbox_status_next_attempt_at (status, next_attempt_at)`.
- `migrations/versions/0002_outbox_table.py` — `revision="0002"`, `down_revision="0001"`; create the
  table and index.
- `app/repository/outbox.py` — the enums/dataclasses and `insert`/`load_due`/`load_by_ids`/
  `mark_sent`/`mark_retry`/`mark_failed` above.
- `app/integrations/senders.py` — `Sender` protocol and the three error classes.
- `app/jobs/outbox.py` — `register_sender`, `send_now`, `run`, `OutboxRun`, the backoff and trace
  restoration.

Test files (belong to no step): `tests/test_outbox.py`.

## Size
Files: 6 (5 source + 1 test)
Diff lines: ~430

## Steps
```yaml
- id: S1
  title: Outbox table and migration
  depends_on: []
  files: [app/repository/tables.py, migrations/versions/0002_outbox_table.py]
  done_when: "alembic upgrade head" creates `outbox` with the columns above and the
    (status, next_attempt_at) index exists; asserted against the real Postgres engine.
- id: S2
  title: Repository outbox access
  depends_on: [S1]
  files: [app/repository/outbox.py]
  done_when: insert writes a pending row in the caller's transaction with trace_id from
    current_trace_id() and rolls back with the transaction; load_due filters/orders/limits;
    mark_sent/mark_retry/mark_failed apply the documented transitions.
- id: S3
  title: Sender contract
  depends_on: []
  files: [app/integrations/senders.py]
  done_when: the error hierarchy and Sender protocol import; a fake sender raising
    TemporaryFailure vs PermanentFailure is distinguishable.
- id: S4
  title: Dispatch and retry job
  depends_on: [S2, S3]
  files: [app/jobs/outbox.py]
  done_when: with a registered fake sender, send_now and run dispatch rows, apply the backoff
    schedule, mark failed on PermanentFailure/exhaustion/unknown channel, and restore the row's
    trace id before each send.
```

## Acceptance criteria
1. **P-ADR-004 (same transaction)** — `insert` writes the outbox row in the caller's transaction;
   rolling the transaction back leaves no row (the domain change and its outbox row commit or
   vanish together).
2. **P-ADR-004 (registry + immediate send)** — `register_sender` + `send_now` dispatch a
   freshly-committed row; a `TemporaryFailure` leaves it `pending` for the retry job; a
   `PermanentFailure` marks it `failed`.
3. **P-ADR-004 (idempotency key)** — each row carries `idempotency_key` and the sender receives the
   same value on every attempt and retry.
4. **P-ADR-004 (backoff + terminal)** — a `TemporaryFailure` reschedules the row at
   `now + min(cap, base * 2 ** (failures-1))`, and the row is marked `failed` once `attempts`
   reaches `max_attempts`.
5. **P-ADR-007 / X1 (trace carry-over)** — `insert` stores `current_trace_id()`; `send_now`/`run`
   restore it before each send so the sender observes the original trace id, and `last_error` is
   stored masked (`mask_pii`, ADR-002).
6. **P7 (retry job shape)** — `run(now)` is a plain function testable with a fixed `now`, processes
   only due (`next_attempt_at <= now`) rows, returns `OutboxRun` counts, and never re-dispatches a
   `sent` row.
7. **NFR-4 support** — a fresh row is due immediately (`next_attempt_at == created_at`), so the
   immediate send plus a ≤1-minute retry cadence can meet the confirmation ≤1 min / event ≤5 min
   targets (the end-to-end timings are proven in S-005/S-006/S-011).
8. **NFR-10 + tooling** — `ruff check .`, `ruff format --check .`, `lint-imports`, `spec_check` and
   `pytest` all pass; layering holds (only `app.repository` imports SQLAlchemy; `app.jobs` imports
   repository/integrations but not `sqlalchemy`/`httpx`).

## Test plan
- AC1 — `tests/test_outbox.py::test_insert_is_atomic_with_transaction` (`@pytest.mark.req("P-ADR-004")`).
- AC2 — `::test_send_now_dispatches`, `::test_temporary_failure_leaves_pending`,
  `::test_permanent_failure_marks_failed` (`@pytest.mark.req("P-ADR-004")`).
- AC3 — `::test_idempotency_key_stable_across_retries` (`@pytest.mark.req("P-ADR-004")`).
- AC4 — `::test_backoff_schedule_doubles_and_caps`, `::test_exhausted_row_marked_failed`
  (`@pytest.mark.req("P-ADR-004")`).
- AC5 — `::test_insert_captures_current_trace_id`, `::test_send_restores_row_trace_id`,
  `::test_last_error_is_masked` (`@pytest.mark.req("P-ADR-007")` / `@pytest.mark.req("X1")` /
  `@pytest.mark.req("ADR-002")`).
- AC6 — `::test_run_processes_only_due_rows`, `::test_run_returns_counts`,
  `::test_sent_row_not_redispatched` (`@pytest.mark.req("P7")`).
- AC7 — `::test_fresh_row_due_immediately` (`@pytest.mark.req("NFR-4")`).
- AC8 — exercised by CI (`ruff`, `lint-imports`, `spec_check`, `pytest -q`); a further
  `::test_outbox_table_exists_with_index` (`@pytest.mark.req("NFR-10")`) checks the migration.

## Risks and assumptions
- The `outbox` table is not an entry in `persistence.yaml`'s `tables` — its header already classifies
  the outbox as "platform infrastructure, not a canonical entity", and P7's `job_runs` follows the
  same convention. Its column layout is a code/migration decision, not a spec change (hence
  "Spec impact: none").
- `Sender.send` returns `None`: persisting a partner reference (e.g. `google_event_id`) is the
  later sync handler's job (S-011), not the outbox's.
- No scheduler binary or APScheduler here: `run(now)` is the job function and the "single scheduler
  process" (overview assumption) calls it; the outbox is a drain, so no `job_runs` period row is
  recorded — idempotency comes from row status plus the stable key.
- Backoff defaults (base 60 s, cap 1800 s) match the Google spec's 1→30-minute schedule; the
  email kinds' per-use-case policies (S-005/S-017) and the "up to 24 h" horizon (expressed as
  `max_attempts`) are set at enqueue.
- No advisory lock in this story (single-scheduler assumption); a user-surface send racing the
  retry job is safe because the stable idempotency key de-duplicates at the external system.

Status chosen: ready.