Status: ready

Use case: UC-005
Criteria: UC-005.AC5
Pattern: P7
Spec impact: none

## Summary

Build the 5-minute busy-time poll (P7): refresh the in-memory free/busy cache (S-008) for the next
30 days and compare each Booked appointment against the intervals. `freebusy` merges overlapping and
back-to-back events into one span and returns no event ids, so a busy interval **fully covered by the
combined times of the Booked appointments with a `google_event_id`** is ignored (their own synced
events); any not-covered interval flags **every** Booked appointment it overlaps — no auto-cancel,
no email (C-4). Add the owner-only flagged list (`GET /ui/api/settings/flagged`,
`to_flagged_appointments_view` EX-WEB-4) and render it on O2. No spec change needed.

## Interfaces

`app/repository/appointments.py` (new)
- `load_booked_upcoming(conn, now) -> list[Appointment]` — `status='Booked' AND start_time >= now`,
  ordered by `reference`; rows carry `google_event_id`, one query feeds candidates + coverage set.
- `mark_flagged(conn, reference) -> None` — `UPDATE … SET flagged=true WHERE reference=…` (idempotent).

`app/repository/owner_settings.py` (new)
- `load_flagged_upcoming(conn, now) -> list[Appointment]` — `Booked AND flagged AND start_time >=
  now`, ordered by `start_time, reference`.

`app/service/busy_time.py` (new) — service/repository types only (P-ADR-006):
- `BUSY_WINDOW = timedelta(days=30)`; `BusyInterval` = `app.service.busy_cache.BusyInterval`.
- `BusyReader = Callable[[datetime, datetime], list[BusyInterval] | None]` — `(time_min, time_max)` → fresh
  intervals or `None` (unavailable).
- `@dataclass(frozen=True) BusyTimePoll`: `read_failed=False, checked=0, flagged=0`.
- `flag_affected(appointments, busy) -> list[str]` (pure) — references (appointment order, de-duped) of
  every Booked appointment overlapped (`start_time < interval.end and end_time > interval.start`) by a
  busy interval not fully covered by the own-event set. Own-event set = `[start_time, end_time]` of the
  `google_event_id is not None` appointments, merged across overlapping **and adjacent** spans
  (`next.start <= current.end`); fully covered iff some merged span has `start <= interval.start and
  end >= interval.end`.
- `poll(database_url, reader, now) -> BusyTimePoll` — `load_booked_upcoming`; `busy = reader(now,
  now + BUSY_WINDOW)`; `None` → `read_failed=True` and cache untouched (R-INT-7); else
  `busy_cache.put(busy, now)` + `mark_flagged` each flagged reference in its own transaction; returns
  `checked=len(appointments)`, `flagged=len(refs)`.

`app/service/settings.py` (new)
- `list_flagged_appointments(database_url, now) -> list[Appointment]` — wraps
  `owner_settings_repo.load_flagged_upcoming`.

`app/jobs/busy_time.py` (new)
- `BusyReaderFactory = Callable[[], BusyReader]`; `register_busy_reader_factory(factory)`.
- `make_busy_reader_factory(*, database_url, encryption_key, client_id, client_secret)` —
  `load_google_credentials`; `None` → always-`None` reader (no network); else refresh token once, close
  over `calendar_id`+token, map `freebusy` integration intervals to cache `BusyInterval`s, exception → `None`.
- `run(database_url, now) -> BusyTimePoll` — `new_trace()`; advisory lock `busy_time` (P7); busy → log
  "skipped" + all-zero; else `poll(...)` + one `info` line.

`app/jobs/wiring.py` — in `register_senders`, register the busy reader factory (same args as the
event-status factory).

`app/jobs/scheduler.py` — import `busy_time`; append `Job("busy_time", busy_time.run,
interval=timedelta(minutes=5))` after `event_status`.

`app/mapping/web_ui.py` (new)
- `to_flagged_appointments_view(*, appointments, timezone: str) -> dict` — EX-WEB-4 byte-for-byte;
  `appointments` = list of dicts with `customer_name`, `customer_phone`, `customer_email`,
  `start_time`. Output `{"flaggedAppointments": [{"name","phone","email","dateTime"}]}`; `phone` → `""`
  when `None`; `dateTime` in the business time zone via the existing `%A %d %B, %H:%M` pattern.

`app/api/owner_settings.py` (new route)
- `GET /ui/api/settings/flagged` — owner-only (`require_role("owner")`, 401 without session); returns
  `to_flagged_appointments_view` over `list_flagged_appointments`, timezone from
  `slot_list.get_settings(...).business_timezone`.

`web/src/screens/OwnerSettings.tsx` — when `flaggedCount > 0`, `bffGet("/settings/flagged")` and
render each `{name, phone, email, dateTime}` plus the guidance note; "Nothing to check." at 0.

## Files to change

- `app/repository/appointments.py` — `load_booked_upcoming`, `mark_flagged`.
- `app/repository/owner_settings.py` — `load_flagged_upcoming`.
- `app/service/busy_time.py` — new: `flag_affected`, `poll`, `BusyTimePoll`.
- `app/service/settings.py` — `list_flagged_appointments`.
- `app/jobs/busy_time.py` — new: `run`, `register_busy_reader_factory`, `make_busy_reader_factory`.
- `app/jobs/wiring.py` — register the busy reader factory.
- `app/jobs/scheduler.py` — register `busy_time` at 5 minutes.
- `app/mapping/web_ui.py` — `to_flagged_appointments_view` (EX-WEB-4).
- `app/api/owner_settings.py` — `GET /ui/api/settings/flagged`.
- `web/src/screens/OwnerSettings.tsx` — fetch + render the list.

Test files (no step): `tests/test_busy_time_service.py` (new), `tests/test_busy_time_job.py` (new),
`tests/test_flagged_appointments_api.py` (new), `tests/test_repository_appointments.py` (extend),
`tests/test_scheduler.py` (extend), `web/src/screens/OwnerSettings.test.tsx` (extend).

## Size

Files: 16 (10 source + 6 test) · Diff lines: ~440

## Steps

```yaml
- id: S1
  title: Flagging repository and service
  depends_on: []
  files: [app/repository/appointments.py, app/service/busy_time.py]
  done_when: >-
    poll flags a Booked appointment overlapped by a not-covered interval; two back-to-back Synced
    appointments as one merged interval flag neither; a block past three back-to-back Synced
    appointments flags all three; a None reader sets read_failed and changes nothing — against Postgres.
- id: S2
  title: Busy-time job, wiring and scheduler registration
  depends_on: [S1]
  files: [app/jobs/busy_time.py, app/jobs/wiring.py, app/jobs/scheduler.py]
  done_when: >-
    run polls under the busy_time lock (all-zero when skipped); the factory is always-None when not
    connected and otherwise maps scripted freebusy with one token refresh; REGISTERED_JOBS gains
    ("busy_time", 5 min) and register_senders registers the factory.
- id: S3
  title: Flagged list — read, mapping and BFF endpoint
  depends_on: []
  files: [app/repository/owner_settings.py, app/service/settings.py, app/mapping/web_ui.py,
    app/api/owner_settings.py]
  done_when: >-
    GET /ui/api/settings/flagged returns EX-WEB-4 per flagged upcoming appointment (empty when none; 401
    without a session); to_flagged_appointments_view maps EX-WEB-4 byte-for-byte.
- id: S4
  title: Render the flagged list on O2
  depends_on: [S3]
  files: [web/src/screens/OwnerSettings.tsx]
  done_when: >-
    OwnerSettings fetches /settings/flagged when flaggedCount > 0 and renders each row; "Nothing to
    check." at 0 — provable by OwnerSettings.test.tsx with bffGet mocked.
```

## Acceptance criteria

1. **UC-005.AC5** — 2 Booked appointments on Friday afternoon; the owner blocks that Friday → both
   stay `Booked`, no cancellation email, `flagged` becomes true, and the owner sees a list of the 2
   affected appointments with the customer's name, phone, email and the appointment's date and time.

## Test plan

- `test_busy_time_service.py` (`UC-005.AC5`): two overlapping Booked flagged, an outside one not, no
  `email_log`/outbox email rows; back-to-back merged interval flags neither; a block extending past
  three back-to-back flags all three; own interval does not flag a Synced appointment but flags a
  `google_event_id`-`NULL` one; `None` reader (`P7`) → `read_failed=True`, cache and flags unchanged.
- `test_busy_time_job.py` (`P7`, `UC-005.AC5`): run skips under a held lock, otherwise polls via the
  factory; factory not-connected / `freebusy`-mapping / register_senders.
- `test_flagged_appointments_api.py` (`UC-005.AC5`, `EX-WEB-4`): 401 without session; with one, both
  flagged appointments return `name/phone/email/dateTime` in the business time zone.
- EX-WEB-4 byte-for-byte — auto-covered by `tests/test_consumer_examples.py`.
- `test_repository_appointments.py` (extend): `load_booked_upcoming` filters `Booked, start_time >=
  now` in reference order; `mark_flagged` flips only `flagged`.
- `test_scheduler.py::test_ac4_registered_jobs_names_and_schedules` (`P7`): list gains `busy_time` at
  5 minutes.
- `web/src/screens/OwnerSettings.test.tsx` (`[UC-005.AC5]`): `flaggedCount: 2` + mocked
  `/settings/flagged` renders rows; `flaggedCount: 0` shows "Nothing to check." without the call.

## Risks and assumptions

- **Coverage-based exclusion, not equality** (Ravi, 2026-12-13): an exactly-equal test would flag
  back-to-back bookings once `freebusy` merges them; excluding only intervals fully covered by the
  merged times of `google_event_id`-bearing Booked appointments is the fix.
- **Recorded limitation — an owner's own event directly beside a booking can still flag it**: Google
  merges the booking's event with the adjacent owner event into one uncovered span, a false positive
  the owner resolves on the list.
- **The flag is never cleared here** — `mark_flagged` only sets true (overview; S-016 leaves
  `flagged`); the list grows until the owner resolves it.
- **Cache stays process-local (R-SRC-4)**; a failed read keeps the old stamp (R-INT-7); the
  `now + 30 days` window covers upcoming appointments (INV-2).
- **"No email" proven by assertion** — the flag path writes no outbox rows, so `email_log`/outbox stay
  empty.
- **No new config, migration, dependency or `.importlinter` change.**

Status chosen: ready.