Status: ready

Use case: UC-006
Criteria: UC-006.AC1
Pattern: P7
Spec impact: none

## Summary

Build the 5-minute event-status poll (a P7 scheduled job): for every Synced Booked appointment that has
not ended, read its Google event by the stored `google_event_id`. A gone event — HTTP 200 with
`status: "cancelled"`, or HTTP 410 — marks the appointment `Cancelled`, freeing its slot; a moved
event (different `start`/`end`) marks it `Cancelled` and adds the new time to the in-memory busy cache.
No spec change: UC-006.AC1, `consumers/google-calendar.md` (the P4 event-status flow), the canonical
model and `persistence.yaml` already describe this.

## Interfaces

`app/integrations/google_calendar.py`
- `@dataclass(frozen=True) EventTime`: `start: datetime`, `end: datetime` (UTC-aware).
- `get_event(*, calendar_id: str, event_id: str, access_token: str,
  client: httpx.Client | None = None) -> EventTime | None` — GET
  `/calendars/{calendar_id}/events/{event_id}`. Returns `EventTime` for a live event; `None` when the
  event is gone: HTTP 410, or HTTP 200 whose body has `status: "cancelled"` (a cancelled event
  has no required `start`/`end`). A live 200 missing `start.dateTime`/`end.dateTime` raises
  `PermanentFailure`; other 4xx (including 404) too; 429/5xx/timeout raise `TemporaryFailure`. `_call` gains a
  `gone_ok: bool = False` flag: when True, 410 returns the response instead of raising.

`app/repository/appointments.py`
- `load_synced_booked(conn, now: datetime) -> list[Appointment]` — `status='Booked' AND
  google_sync_status='Synced' AND google_event_id IS NOT NULL AND end_time > now`, ordered by
  `reference`, rows mapped via `appointment_from_row`.
- `mark_cancelled(conn, reference: str) -> None` — `UPDATE … SET status='Cancelled' WHERE reference=…`
  (only `status` changes; frees the slot via the INV-1 partial index and `status='Booked'` filters).

`app/service/event_status.py` (new) — owns only service/repository types (P-ADR-006):
- `@dataclass(frozen=True) EventDeleted`, `@dataclass(frozen=True) EventPresent(start, end)`,
  `@dataclass(frozen=True) EventUnavailable`; `EventRead = EventDeleted | EventPresent | EventUnavailable`.
- `Reader = Callable[[str], EventRead]` (event_id → result).
- `@dataclass(frozen=True) EventStatusPoll`: `checked=0, deleted=0, moved=0, errors=0`.
- `poll(database_url: str, reader: Reader, now: datetime) -> EventStatusPoll` — load Synced Booked,
  not-ended rows, then per row in its own transaction:
  `EventDeleted` → `mark_cancelled` (`deleted += 1`); `EventPresent` with `(start, end)` differing from
  the appointment (exact instant equality) → `mark_cancelled` then
  `busy_cache.put((busy_cache.get(now) or []) + [BusyInterval(start, end)], now)` (`moved += 1`);
  equal → no-op; `EventUnavailable` → `errors += 1`, untouched. `checked += 1` every row; one failing
  item never stops the run (P7).

`app/jobs/event_status.py` (new)
- `ReaderFactory = Callable[[], Reader]`; module `_reader_factory: ReaderFactory | None = None`;
  `register_reader_factory(factory) -> None`.
- `make_reader_factory(*, database_url, encryption_key, client_id, client_secret) -> ReaderFactory` —
  each call `load_google_credentials`; `None` (not connected) → reader always yields `EventUnavailable()`
  (no network). Otherwise `refresh_access_token` once and return a reader closing over `calendar_id` +
  token: `EventTime`→`EventPresent`, `None`→`EventDeleted`, any exception→`EventUnavailable`.
- `run(database_url: str, now: datetime) -> EventStatusPoll` — `new_trace()`, advisory lock
  `event_status` (P7); busy → log "skipped", return all-zero `EventStatusPoll()`; else
  `poll(database_url, _reader_factory(), now)` and log one `info` line with the counts.

`app/jobs/wiring.py` — in `register_senders`, add
`event_status.register_reader_factory(event_status.make_reader_factory(database_url=…,
encryption_key=…, client_id=…, client_secret=…))`.

`app/jobs/scheduler.py` — append `Job("event_status", event_status.run, interval=timedelta(minutes=5))`
to `REGISTERED_JOBS` (NFR-4: every 5 min → seen within the 15-minute window).

## Files to change

- `app/integrations/google_calendar.py` — `EventTime`, `get_event`, `_call` `gone_ok`.
- `app/repository/appointments.py` — `load_synced_booked` (with `now`), `mark_cancelled`.
- `app/service/event_status.py` — new: `EventRead` types and `poll`.
- `app/jobs/event_status.py` — new: `run`, `register_reader_factory`, `make_reader_factory`.
- `app/jobs/wiring.py` — register the reader factory.
- `app/jobs/scheduler.py` — register the 5-minute job.

Test files (no step): `tests/test_event_status.py` (new), `tests/test_google_calendar.py`,
`tests/test_repository_appointments.py`, `tests/test_scheduler.py` (extend).

## Size

Files: 10 (6 source + 4 test) · Diff lines: ~380

## Steps

```yaml
- id: S1
  title: Google event read (get_event)
  depends_on: []
  files: [app/integrations/google_calendar.py]
  done_when: get_event returns EventTime on a 200 live event, None on 200 status="cancelled"
    (no start/end), None on 410, TemporaryFailure on 429/5xx/timeout, PermanentFailure on
    other 4xx (including 404) and on a live 200 missing start/end — via httpx.MockTransport.
- id: S2
  title: Repository read/write helpers
  depends_on: []
  files: [app/repository/appointments.py]
  done_when: load_synced_booked(conn, now) returns only Booked+Synced+non-null-event+end_time>now
    rows in reference order; mark_cancelled flips only status to Cancelled — against Postgres.
- id: S3
  title: Event-status poll service
  depends_on: [S2]
  files: [app/service/event_status.py]
  done_when: poll with an injected Reader cancels a deleted event (slot re-offered by list_slots),
    cancels a moved event and buses its new [start, end], leaves an unchanged appointment Booked,
    skips an EventUnavailable item (counted) without stopping the rest; counts match.
- id: S4
  title: Job, reader wiring and scheduler registration
  depends_on: [S1, S3]
  files: [app/jobs/event_status.py, app/jobs/wiring.py, app/jobs/scheduler.py]
  done_when: run delegates to poll under the lock (all-zero when skipped); make_reader_factory
    yields EventUnavailable when not connected and maps a scripted get_event to
    EventPresent/Deleted/Unavailable; REGISTERED_JOBS gains ("event_status", 5 min) and
    register_senders registers the factory.
```

## Acceptance criteria

1. **UC-006.AC1** — delete: a Synced Booked appointment whose Google event answers 200
   `status: "cancelled"` (or 410) becomes `Cancelled` within the poll (≤15 min given the 5-min
   job) and its slot is offered again. Move: the original appointment becomes `Cancelled` and the
   event's new `[start, end]` goes into the busy cache. Unchanged events alter nothing.

## Test plan

- `tests/test_event_status.py::test_deleted_event_cancels_and_frees_slot` (`@pytest.mark.req("UC-006.AC1")`):
  seed a Synced Booked appointment; `Reader` returns `EventDeleted()`; `poll(...)` → `status ==
  Cancelled` and `list_slots` (empty busy) offers the slot again.
- `tests/test_event_status.py::test_moved_event_cancels_and_busies_new_time` (`@pytest.mark.req("UC-006.AC1")`):
  `Reader` returns `EventPresent(new_start, new_end)`; `poll(...)` → `status == Cancelled` and
  `busy_cache.get(now)` contains `BusyInterval(new_start, new_end)`.
- `tests/test_event_status.py::test_ended_appointment_is_not_polled` (`@pytest.mark.req("UC-006.AC1")`):
  a Synced Booked row with `end_time <= now` is never read (checked count stays 0).
- `tests/test_event_status.py::test_unchanged_event_stays_booked` and
  `::test_unavailable_item_is_skipped_and_counted_error` (plain/P7) — status unchanged, no cache write,
  `errors`/`checked` correct, one unavailable item does not stop the rest.
- `tests/test_event_status.py::test_run_takes_lock_and_skips` (`@pytest.mark.req("P7")`): with a
  registered factory and the advisory lock held, `run` returns all-zero; unheld, it drives a scripted
  factory to completion.
- `tests/test_google_calendar.py::{test_get_event_returns_time, test_get_event_none_on_cancelled_200,
  test_get_event_none_on_410,
  test_get_event_permanent_failure_on_404, test_get_event_raises_on_transport_and_other_4xx,
  test_get_event_permanent_on_live_missing_times}` (`@pytest.mark.req("P1")`, extend): the
  cancelled-200 case asserts a `status: "cancelled"` body with no `start`/`end` returns `None`.
- `tests/test_repository_appointments.py::{test_load_synced_booked_filters, test_mark_cancelled_sets_status}`
  (extend, plain).
- `tests/test_scheduler.py::test_ac4_registered_jobs_names_and_schedules` (extend): job list becomes
  `["outbox", "daily_update", "retention", "event_status"]` with `event_status` at
  `interval=timedelta(minutes=5)` (`@pytest.mark.req("P7")`).

## Risks and assumptions

- **200 `status: "cancelled"` and 410 are "deleted"; 404 is "could not read".** (Changed at PR review by the
  owner.) A 404 can also mean the event is not in the calendar being asked, for example after the owner
  reconnects a different Google account, and treating it as deleted would cancel every upcoming appointment.
  It counts as an error and the appointment stays `Booked`. Accepted tradeoff: an event Google has permanently
  purged also answers 404, so its appointment stays `Booked` and logs an error on each run.
- **Moved = start or end differs, exact-instant equality.** Both sides are UTC-aware (the integration
  normalises via `_parse_instant`; appointments are stored UTC, R-SRC-6), so `==` compares instants. A
  change to either bound (including a duration-only change) counts as a move.
- **"Busy" rides the process-local cache, not the database.** `busy_cache` is in-memory (R-SRC-4 /
  single-replica assumption); the poll writes the moved interval, and the moved event staying in Google
  also reaches the free/busy read. The AC test asserts the in-process write; sharing is out of scope
  (S-015 owns the free/busy fill).
- **Only not-ended appointments are read.** `end_time > now`, so a past appointment is never re-read —
  a late deletion of an already-finished appointment is not detected (its slot was never re-offerable).
- **Cancellation changes only `status`.** `google_sync_status` stays `Synced`, `reminder_status`/
  `flagged` untouched; the reminder job (S-017) skips Cancelled by `status`, and the flag list filters
  on `status='Booked'`.
- **A malformed live 200 is an error, never a deletion.** A 200 whose `status` is not `cancelled` but
  lacks `start`/`end` raises `PermanentFailure` → `EventUnavailable` (counted, appointment untouched).
- **Token refresh once per run.** The reader refreshes when the run builds it, not at process start; a
  not-connected portal short-circuits to `EventUnavailable` with no network call.
- **No new config, migration, or `.importlinter` change** — reuses `Settings.google_*`,
  `encryption_key`, and the existing layering (jobs → service/integrations already permitted).

Status chosen: ready.