Status: ready
Use case: UC-005 (and UC-001)
Criteria: UC-001.AC4, UC-001.AC9
Pattern: P7
Spec impact: architecture

## Summary

Move the free/busy cache from per-process memory to a Postgres `busy_cache` table so the
scheduler process's busy-time poll is visible to the api process that serves slots and Confirm,
and run that poll every 4 minutes (not 5) so a fresh entry is always present before the previous
one ages out. The 5-minute freshness rule and its boundary are unchanged; the table stores only
each busy span's start and end instants plus a freshness stamp (and a surrogate id), never event
titles or ids.

## Interfaces

Repository (`app/repository/busy_cache.py`, new — conn-based, SQLAlchemy stays in this layer):

- `load(conn) -> tuple[datetime | None, list[tuple[datetime, datetime]]]` — returns the current
  `(stamped_at, spans)`; `stamped_at is None` when the table is empty. Spans are plain
  `(start, end)` pairs, not `BusyInterval`.
- `replace(conn, spans: list[tuple[datetime, datetime]], stamped_at: datetime) -> None` — delete
  all rows and insert the new spans, every row stamping `stamped_at`.
- `clear(conn) -> None` — delete all rows.

Service (`app/service/busy_cache.py`, changed — owns TTL, no SQLAlchemy):

- `BUSY_CACHE_TTL = timedelta(minutes=5)` — unchanged.
- `BusyInterval(start, end)` frozen dataclass — unchanged.
- `class BusyTimeCache(database_url: str)` — replaces the module-level `busy_cache` singleton:
  - `get(now) -> list[BusyInterval] | None` — `None` when empty or when
    `now - stamped_at >= BUSY_CACHE_TTL` (stale reads as absent); else the intervals.
  - `put(intervals: list[BusyInterval], now) -> None` — wholesale replace, stamped `now`.
  - `clear() -> None`.

Scheduling (`app/jobs/scheduler.py`, changed):

- `REGISTERED_JOBS` — the `busy_time` job's `interval` becomes `timedelta(minutes=4)`;
  `event_status` stays at 5 minutes. `_POLL_SECONDS = 5` is unchanged. The invariant a test
  pins: `busy_time.interval + timedelta(seconds=_POLL_SECONDS) < BUSY_CACHE_TTL`.

Endpoints and error shapes are unchanged: `GET /ui/api/slots` returns `200` with the existing
`to_slot_list_view` body; `POST /ui/api/bookings` keeps `201`/`409`/`422`. The Confirm fallback
(UC-001.AC9) reads `BusyTimeCache.get` when the Google re-check is slow or unavailable; the slot
list reads it through `slot_list.list_slots`.

## Files to change

Spec (edited in this run):

- `specs/architecture/persistence.yaml` — `busy_cache` under `platform_tables`; the poll cadence
  note now says "every 4 minutes".
- `specs/architecture/overview.md` — jobs component and the busy-time-cache assumption list the
  4-minute busy-time poll and the shared table.
- `specs/architecture/patterns.md` — the P7 "in this project" block lists the 4-minute
  busy-time poll alongside the 5-minute event-status poll.
- `specs/architecture/decisions/ADR-004-busy-time-cache-in-postgres.md` — new ADR (created in
  this run) recording the table and the 4-minute cadence rationale.

Code:

- `app/repository/tables.py` — add the `busy_cache` table definition.
- `app/repository/busy_cache.py` — new: `load` / `replace` / `clear`.
- `migrations/versions/0007_busy_cache.py` — new migration creating `busy_cache`.
- `app/service/busy_cache.py` — rewrite: keep `BusyInterval` + `BUSY_CACHE_TTL`, replace the
  in-memory `BusyTimeCache` with the database-backed one; delete the module singleton.
- `app/service/busy_time.py` — `poll` writes via `BusyTimeCache(database_url).put(...)` instead
  of the singleton; docstring "5-minute" → "4-minute".
- `app/jobs/busy_time.py` — docstrings "every 5 minutes" → "every 4 minutes" (no behaviour
  change; the interval lives in the scheduler).
- `app/service/event_status.py` — moved-event append uses `BusyTimeCache(database_url)` get/put.
- `app/api/web_bff.py` — slots and `_rechecked_busy` read via
  `BusyTimeCache(settings.database_url)`.
- `app/jobs/scheduler.py` — `busy_time` interval `timedelta(minutes=4)`.

Test files (belong to no step; the tester writes or updates them): `tests/test_busy_cache.py`,
`tests/test_busy_time_service.py`, `tests/test_event_status.py`, `tests/test_slot_api.py`,
`tests/test_booking_api.py`, `tests/test_google_calendar_recheck.py`, `tests/test_scheduler.py`;
a new `tests/test_busy_cache_repository.py` is optional.

## Size

Files: ~20 changed/created (13 spec+code, 7 test files, plus the optional repository test)
Diff lines: ~380

## Steps

```yaml
- id: S1
  title: Cache table, migration and repository
  depends_on: []
  files:
    - specs/architecture/persistence.yaml
    - specs/architecture/overview.md
    - specs/architecture/patterns.md
    - specs/architecture/decisions/ADR-004-busy-time-cache-in-postgres.md
    - app/repository/tables.py
    - app/repository/busy_cache.py
    - migrations/versions/0007_busy_cache.py
  done_when: alembic upgrade head creates ``busy_cache`` (id, start_time, end_time, stamped_at),
    and ``load``/``replace``/``clear`` round-trip intervals against the real database. The old
    in-memory cache still works, so the app stays importable and green.

- id: S2
  title: Database-backed BusyTimeCache, callers and the 4-minute poll
  depends_on: [S1]
  files:
    - app/service/busy_cache.py
    - app/service/busy_time.py
    - app/jobs/busy_time.py
    - app/service/event_status.py
    - app/api/web_bff.py
    - app/jobs/scheduler.py
  done_when: a ``busy_time`` poll run writes intervals that a *fresh* ``BusyTimeCache`` instance
    over the same database reads (no shared process state); the slot list filters the owner's
    busy times and the Confirm fallback reads the same cached data; a stale entry reads as
    ``None`` (UC-001.AC4, UC-001.AC9); and ``busy_time``'s interval plus the scheduler's poll
    delay is shorter than ``BUSY_CACHE_TTL`` (ADR-004).
```

## Acceptance criteria

- **UC-001.AC4** Busy times written by the `busy_time` poll (and the `event_status` append) are
  seen by the slot list when the writer and reader do not share memory — e.g. two `BusyTimeCache`
  instances over the same database, or clearing any in-process state between write and read.
- **UC-001.AC9** The same database-backed value is what Confirm's fallback reads when its Google
  3-second free/busy re-check is unavailable, so Confirm still answers within the target from
  cached data.
- **ADR-004** A stale entry (stamp at or past the 5-minute TTL) reads as absent from the
  database cache, exactly as the in-memory store did.
- **ADR-004** The `busy_time` job's interval plus the scheduler's poll delay is shorter than the
  5-minute cache lifetime, so a successful poll always lands before the previous entry ages out.

## Test plan

- UC-001.AC4 — extend `tests/test_busy_time_service.py`: run `busy_time.poll` (writes), then read
  through a new `BusyTimeCache(database_url)` and/or `slot_list.list_slots`; assert the owner's
  busy span drops the overlapping slots. Cover the event-status append the same way in
  `tests/test_event_status.py`.
- UC-001.AC9 — extend `tests/test_booking_api.py` / `tests/test_google_calendar_recheck.py`: with
  the cache seeded through a separate instance and Google unreadable, Confirm still falls back to
  the cached intervals.
- ADR-004 — extend `tests/test_busy_cache.py`: `put` then `get` fresh just inside the TTL, `None`
  at exactly the TTL (stale reads as absent), overwrite and clear with separate instances over
  the same database.
- ADR-004 — extend `tests/test_scheduler.py`: change the AC4 assertion to
  `busy_time.interval == timedelta(minutes=4)` and add a test that
  `busy_time.interval + timedelta(seconds=sched._POLL_SECONDS) < BUSY_CACHE_TTL`.

## Risks and assumptions

- The `event_status` append keeps the current read-then-replace sequence (`put(get() + [x])`);
  across processes two concurrent appends could interleave and drop one interval. This matches
  the existing best-effort overlay and self-heals at the next busy-time poll, which replaces the
  whole table from Google's free/busy — no extra locking is planned.
- Assumed the table may carry a surrogate `id` and `stamped_at` beside `start_time`/`end_time`;
  "only start and end instants" is read as "no event titles/ids or other event details", not "no
  cache-control columns". The ADR records this.
- Reading every 4 minutes still satisfies R-INT-2's "read the owner's busy times every 5
  minutes" (a read happens at least that often), so the consumer spec and requirements are left
  unchanged; only the architecture description of the poll cadence is updated.
- Slot/booking endpoints' public contracts and status codes are unchanged, so no web-ui consumer
  spec or BFF mapping change is needed.

Status: ready — the story and the discussion's 4-minute cadence are clear enough to build.