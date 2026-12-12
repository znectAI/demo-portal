Status: ready

Use case: UC-006
Criteria: UC-006.AC1
Pattern: P7
Spec impact: none

## Summary

Build the 5-minute event-status poll (a P7 scheduled job): for every Booked appointment with a
`google_sync_status=Synced` Google event, read its event by the stored `google_event_id`. A deleted
event (HTTP 404) marks the appointment `Cancelled`, freeing its slot; a moved event marks it
`Cancelled` and adds the event's new time to the in-memory busy cache. No spec change: UC-006.AC1,
`consumers/google-calendar.md` (P4 event-status flow), the canonical `Appointment.status`/`google_event_id`
and `persistence.yaml` already describe this.

## Interfaces

`app/integrations/google_calendar.py`
- `@dataclass(frozen=True) EventTime`: `start: datetime`, `end: datetime` (UTC-aware instants).
- `get_event(*, calendar_id: str, event_id: str, access_token: str,
  client: httpx.Client | None = None) -> EventTime | None` — GET
  `/calendars/{calendar_id}/events/{event_id}`; returns the parsed `start`/`end`, or `None` on HTTP 404
  (the owner deleted the event). Other 4xx raises `PermanentFailure`; 429/5xx/timeout raises
  `TemporaryFailure` (same `_call` mapping as `freebusy`; `_call` grows a `not_found_ok: bool = False`
  flag so 404 returns the response instead of raising).

`app/repository/appointments.py`
- `load_synced_booked(conn) -> list[Appointment]` — `status='Booked' AND
  google_sync_status='Synced' AND google_event_id IS NOT NULL` ordered by `reference`, mapped via
  `appointment_from_row`.
- `mark_cancelled(conn, reference: str) -> None` — `UPDATE … SET status='Cancelled' WHERE
  reference=…` (only `status` changes; frees the slot via the INV-1 partial index and
  `load_booked_intervals`/`count_upcoming_booked`, which filter on `status='Booked'`).

`app/service/event_status.py` (new) — service owns only service/repository types (P-ADR-006):
- `@dataclass(frozen=True) EventDeleted` — the event no longer exists (404).
- `@dataclass(frozen=True) EventPresent`: `start: datetime`, `end: datetime`.
- `@dataclass(frozen=True) EventUnavailable` — read failed / not connected / revoked.
- `EventRead = EventDeleted | EventPresent | EventUnavailable`.
- `Reader = Callable[[str], EventRead]` — `event_id -> read result`.
- `@dataclass(frozen=True) EventStatusPoll`: `checked: int = 0`, `deleted: int = 0`,
  `moved: int = 0`, `errors: int = 0`.
- `poll(database_url: str, reader: Reader, now: datetime) -> EventStatusPoll` — load Synced Booked
  appointments, then per appointment apply in its own transaction:
  - `EventDeleted` → `mark_cancelled`; `deleted += 1`.
  - `EventPresent` whose `start`/`end` differ (exact instant equality) from the appointment →
    `mark_cancelled`, then `busy_cache.put((busy_cache.get(now) or []) +
    [BusyInterval(start, end)], now)` (new time treated as busy); `moved += 1`.
  - `EventPresent` equal → no-op.
  - `EventUnavailable` → `errors += 1`, appointment untouched.
  `checked += 1` for every appointment; one failing item never stops the run (P7).

`app/jobs/event_status.py` (new)
- `ReaderFactory = Callable[[], Reader]`; module `_reader_factory: ReaderFactory | None = None`.
- `register_reader_factory(factory: ReaderFactory) -> None`.
- `make_reader_factory(*, database_url: str, encryption_key: str, client_id: str,
  client_secret: str) -> ReaderFactory` — each call loads `load_google_credentials`; when `None`
  (not connected) returns a reader that always yields `EventUnavailable()` with no network call;
  otherwise `refresh_access_token` once and return a reader `event_id -> EventRead` mapping
  `get_event`'s `EventTime`→`EventPresent`, `None`→`EventDeleted`, and caught
  `TemporaryFailure`/`PermanentFailure`→`EventUnavailable`.
- `run(database_url: str, now: datetime) -> EventStatusPoll` — `new_trace()`, take the advisory lock
  `event_status` (P7); when the lock is busy log "skipped" and return an all-zero `EventStatusPoll`;
  else call `poll(database_url, _reader_factory(), now)` and log one `info` line with the counts.

`app/jobs/wiring.py` — in `register_senders`, add
`event_status.register_reader_factory(event_status.make_reader_factory(database_url=…,
encryption_key=…, client_id=…, client_secret=…))` (registers in the api, scheduler and daily-update
processes alike; only the scheduler runs it).

`app/jobs/scheduler.py` — add `Job("event_status", event_status.run, interval=timedelta(minutes=5))`
to `REGISTERED_JOBS` (NFR-4: poll runs every 5 min, so a change is seen within the 15-minute window).

## Files to change

- `app/integrations/google_calendar.py` — `EventTime`, `get_event`, `_call` 404 flag.
- `app/repository/appointments.py` — `load_synced_booked`, `mark_cancelled`.
- `app/service/event_status.py` — new: `EventRead` types and `poll`.
- `app/jobs/event_status.py` — new: `run`, `register_reader_factory`, `make_reader_factory`.
- `app/jobs/wiring.py` — register the reader factory.
- `app/jobs/scheduler.py` — register the 5-minute job.

Test files (no step): `tests/test_event_status.py` (new),
`tests/test_google_calendar.py` (extend), `tests/test_repository_appointments.py` (extend),
`tests/test_scheduler.py` (extend).

## Size

Files: 10 (6 source + 4 test) · Diff lines: ~380

## Steps

```yaml
- id: S1
  title: Google event read (get_event)
  depends_on: []
  files: [app/integrations/google_calendar.py]
  done_when: get_event returns EventTime with the parsed UTC start/end on a 200, None on a 404,
    and raises TemporaryFailure on 429/5xx/timeout and PermanentFailure on other 4xx — via
    httpx.MockTransport, no live Google.
- id: S2
  title: Repository read/write helpers
  depends_on: []
  files: [app/repository/appointments.py]
  done_when: load_synced_booked returns only Booked, Synced, google_event_id-not-null rows in
    reference order (Pending/Failed/Cancelled/null-event rows excluded); mark_cancelled flips only
    status to Cancelled — both against migrated Postgres.
- id: S3
  title: Event-status poll service
  depends_on: [S2]
  files: [app/service/event_status.py]
  done_when: poll with an injected Reader cancels a deleted-event appointment (slot freed so
    list_slots offers it again), cancels a moved-event appointment and puts its new [start, end]
    into busy_cache, leaves an unchanged appointment Booked, and skips an EventUnavailable item
    (counted as error) without stopping the others; counts match.
- id: S4
  title: Job, reader wiring and scheduler registration
  depends_on: [S1, S3]
  files: [app/jobs/event_status.py, app/jobs/wiring.py, app/jobs/scheduler.py]
  done_when: event_status.run delegates to poll under the advisory lock and returns all-zero when
    skipped; make_reader_factory yields EventUnavailable when not connected and maps a scripted
    get_event to PagePresent/Deleted/Unavailable; REGISTERED_JOBS gains ("event_status", 5 min) and
    register_senders registers the factory.
```

## Acceptance criteria

1. **UC-006.AC1** — delete: a Synced Booked appointment whose Google event 404s becomes `Cancelled`
   within the poll (≤15 min given the 5-min job) and its slot is offered again. Move: the original
   appointment becomes `Cancelled` and the event's new `[start, end]` is added to the busy cache.
   Unchanged events alter nothing.

## Test plan

- `tests/test_event_status.py::test_deleted_event_cancels_and_frees_slot`
  (`@pytest.mark.req("UC-006.AC1")`): seed a Synced Booked appointment; `Reader` returns
  `EventDeleted()`; `poll(...)` → `status == Cancelled` and `list_slots` (empty busy) offers the
  slot again.
- `tests/test_event_status.py::test_moved_event_cancels_and_busies_new_time`
  (`@pytest.mark.req("UC-006.AC1")`): `Reader` returns `EventPresent(new_start, new_end)` (different
  from the appointment's); `poll(...)` → `status == Cancelled` and `busy_cache.get(now)` contains a
  `BusyInterval(new_start, new_end)`.
- `tests/test_event_status.py::test_unchanged_event_stays_booked` and
  `::test_unavailable_item_is_skipped_and_counted_error` (plain/P7) — status unchanged, no cache
  write, `errors`/`checked` correct, and a raising/unavailable reader on one item does not stop the
  rest.
- `tests/test_event_status.py::test_run_takes_lock_and_skips` (`@pytest.mark.req("P7")`): with a
  registered factory and the advisory lock held, `run` returns an all-zero `EventStatusPoll`; unheld,
  it drives a scripted factory to completion.
- `tests/test_google_calendar.py::{test_get_event_returns_time, test_get_event_none_on_404,
  test_get_event_raises_on_transport_and_auth_errors}` (`@pytest.mark.req("P1")`, extend).
- `tests/test_repository_appointments.py::{test_load_synced_booked_filters,
  test_mark_cancelled_sets_status}` (extend, plain).
- `tests/test_scheduler.py::test_ac4_registered_jobs_names_and_schedules` (extend): assert the job
  list is `["outbox", "daily_update", "retention", "event_status"]` with `event_status` at
  `interval=timedelta(minutes=5)` (`@pytest.mark.req("P7")`).

## Risks and assumptions

- **Moved = start or end differs, exact-instant equality.** Both sides are UTC-aware datetimes (the
  integration normalises to UTC; appointments are stored UTC, R-SRC-6), so `==` compares instants. A
  change to either bound (including a pure duration change) counts as a move.
- **"Busy" rides the process-local cache, not the database.** `busy_cache` is in-memory (R-SRC-4 /
  overview single-replica assumption); the poll writes the moved interval so availability excludes it,
  and — because the moved event stays in Google Calendar — the free/busy read (S-015 / the Confirm
  re-check) reports it too. The AC test asserts the in-process cache write; cross-process sharing is
  out of scope (S-015 owns the free/busy fill).
- **404 only means "deleted".** 401/403 (revoked/expired) and 5xx/timeout read as `EventUnavailable`
  and are counted as errors, never as a cancellation; S-025 owns revocation detection and may be the
  call that discovers it.
- **Cancellation changes only `status`.** `google_sync_status` stays `Synced`, `reminder_status` and
  `flagged` are untouched; the reminder job (S-017) skips Cancelled by reading `status`, and
  `count_flagged_upcoming` already filters on `status='Booked'` so the flag disappears from the owner's
  list.
- **Token refresh once per run.** `make_reader_factory` refreshes the access token when the run builds
  its reader (not at process start, so a long-lived scheduler never acts on a stale token); a
  not-connected portal short-circuits to `EventUnavailable` with no network call.
- **No new config, no migration, no `.importlinter` change** — the job reuses `Settings.google_*`,
  `encryption_key` and the existing layering (jobs → service/integrations are already permitted).

Status chosen: ready.