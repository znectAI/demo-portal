Status: ready
Use case: UC-005 (and UC-001)
Criteria: UC-001.AC4, UC-001.AC9
Pattern: P7
Spec impact: architecture

## Summary

Move the free/busy cache from per-process memory to a Postgres `busy_cache` table so the
scheduler process's 5-minute busy-time poll is visible to the api process that serves slots and
Confirm. The 5-minute freshness rule and its boundary are unchanged; the table stores only each
busy span's start and end instants plus a freshness stamp (plus a surrogate id), never event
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

Endpoints and error shapes are unchanged: `GET /ui/api/slots` returns `200` with the existing
`to_slot_list_view` body; `POST /ui/api/bookings` keeps `201`/`409`/`422`. The Confirm fallback
(UC-001.AC9) reads `BusyTimeCache.get` when the Google re-check is slow or unavailable; the
slot list reads it through `slot_list.list_slots`.

## Files to change

- `specs/architecture/persistence.yaml` — add `busy_cache` under `platform_tables`; fix the
  "never a table" note. (Done in this run.)
- `specs/architecture/overview.md` — replace the busy-time-cache assumption with the shared table.
  (Done in this run.)
- `specs/architecture/decisions/ADR-004-busy-time-cache-in-postgres.md` — new ADR. (Done.)
- `app/repository/tables.py` — add the `busy_cache` table definition.
- `app/repository/busy_cache.py` — new: `load` / `replace` / `clear`.
- `migrations/versions/0007_busy_cache.py` — new migration creating `busy_cache`.
- `app/service/busy_cache.py` — rewrite: keep `BusyInterval` + `BUSY_CACHE_TTL`, replace the
  in-memory `BusyTimeCache` with the database-backed one; delete the module singleton.
- `app/service/busy_time.py` — `poll` writes via `BusyTimeCache(database_url).put(...)` instead of
  the singleton.
- `app/service/event_status.py` — moved-event append uses `BusyTimeCache(database_url)` get/put.
- `app/api/web_bff.py` — slots and `_rechecked_busy` read via a `BusyTimeCache(settings.database_url)`.

Test files (belong to no step; the tester writes them): `tests/test_busy_cache.py`,
`tests/test_busy_time_service.py`, `tests/test_event_status.py`, `tests/test_slot_api.py`,
`tests/test_booking_api.py`; a new `tests/test_busy_cache_repository.py` is optional.

## Size

Files: 16 changed/created (10 spec+code in the lists above, 6 test files)
Diff lines: ~350

## Steps

```yaml
- id: S1
  title: Cache table, migration and repository
  depends_on: []
  files:
    - specs/architecture/persistence.yaml
    - specs/architecture/overview.md
    - specs/architecture/decisions/ADR-004-busy-time-cache-in-postgres.md
    - app/repository/tables.py
    - app/repository/busy_cache.py
    - migrations/versions/0007_busy_cache.py
  done_when: alembic upgrade head creates ``busy_cache`` (id, start_time, end_time, stamped_at),
    and ``load``/``replace``/``clear`` round-trip intervals against the real database. The old
    in-memory cache still works, so the app stays importable and green.

- id: S2
  title: Database-backed BusyTimeCache and callers
  depends_on: [S1]
  files:
    - app/service/busy_cache.py
    - app/service/busy_time.py
    - app/service/event_status.py
    - app/api/web_bff.py
  done_when: a ``busy_time`` poll run writes intervals that a *fresh* ``BusyTimeCache`` instance
    over the same database reads (no shared process state); the slot list filters the owner's
    busy times and the Confirm fallback reads the same cached data; a stale entry reads as
    ``None`` (UC-001.AC4, UC-001.AC9).
```

## Acceptance criteria

- **UC-001.AC4** Busy times written by the `busy_time` poll (and the `event_status` append) are
  seen by the slot list when the writer and reader do not share memory — e.g. two
  `BusyTimeCache` instances over the same database, or clearing any in-process state between
  write and read.
- **UC-001.AC9** The same database-backed value is what Confirm's fallback reads when its Google
  3-second free/busy re-check is unavailable, so Confirm still answers within the target from
  cached data.
- A stale entry (stamp at or past the 5-minute TTL) reads as absent from the database cache,
  exactly as the in-memory store did (ADR-004; implements R-SRC-4's "at most 5 minutes").

## Test plan

- UC-001.AC4 — extend `tests/test_busy_time_service.py`: run `busy_time.poll` (writes), then read
  through a new `BusyTimeCache(database_url)` and/or `slot_list.list_slots`; assert the owner's
  busy span drops the overlapping slots. Cover the event-status append the same way in
  `tests/test_event_status.py`.
- UC-001.AC9 — extend `tests/test_booking_api.py` / `tests/test_google_calendar_recheck.py`: with
  the cache seeded through a separate instance and Google unreadable, Confirm still falls back to
  the cached intervals.
- ADR-004 — extend `tests/test_busy_cache.py`: `put` then `get` fresh just inside the TTL,
  `None` at exactly the TTL (stale reads as absent), overwrite and clear with separate instances
  over the same database.

## Risks and assumptions

- The `event_status` append keeps the current read-then-replace sequence (`put(get() + [x])`);
  across processes two concurrent appends could interleave and drop one interval. This matches
  the existing best-effort overlay and self-heals at the next 5-minute poll, which replaces the
  whole table from Google's free/busy — no extra locking is planned.
- Assumed the table may carry a surrogate `id` and `stamped_at` beside `start_time`/`end_time`;
  "only start and end instants" is read as "no event titles/ids or other event details", not "no
  cache-control columns". The ADR records this.
- Slot/booking endpoints' public contracts and status codes are unchanged, so no web-ui consumer
  spec or BFF mapping change is needed.

Status: ready.