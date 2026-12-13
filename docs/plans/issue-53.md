Status: ready

Use case: UC-005
Criteria: UC-005.AC5
Pattern: P7
Spec impact: none

## Summary

Build the 5-minute busy-time poll (P7): refresh the in-memory free/busy cache for the next 30 days,
compare each Booked appointment's `[start_time, end_time]` against the intervals, skip the interval
equal to its own portal-created event (a `google_event_id` is set), and set `flagged = true` on any
appointment a foreign interval overlaps — no auto-cancel, no email (C-4). Add the owner-only flagged
list (`GET /ui/api/settings/flagged`, `to_flagged_appointments_view` EX-WEB-4) and render it on O2.
No spec change: UC-005.AC5, EX-WEB-4, `consumers/google-calendar.md` and the model already describe it.

## Interfaces

`app/repository/appointments.py` (new)
- `load_booked_for_flagging(conn, now: datetime) -> list[Appointment]` — `status='Booked' AND
  start_time >= now`, ordered by `reference`, mapped via `appointment_from_row`.
- `mark_flagged(conn, reference: str) -> None` — `UPDATE … SET flagged=true WHERE reference=…`
  (only `flagged` changes; idempotent).

`app/repository/owner_settings.py` (new)
- `load_flagged_upcoming(conn, now: datetime) -> list[Appointment]` — `status='Booked' AND flagged
  AND start_time >= now`, ordered by `start_time` then `reference`.

`app/service/busy_time.py` (new) — service/repository types only (P-ADR-006):
- `BUSY_WINDOW = timedelta(days=30)`; `BusyInterval` = `app.service.busy_cache.BusyInterval`.
- `BusyReader = Callable[[datetime, datetime], list[BusyInterval] | None]` — `(time_min, time_max)`
  → fresh intervals, or `None` when unavailable (not connected / error).
- `@dataclass(frozen=True) BusyTimePoll`: `read_failed=False, checked=0, flagged=0`.
- `flag_affected(appointments, busy) -> list[str]` (pure) — references overlapped by a foreign
  interval (`start_time < end AND end_time > start`); an interval exactly equal to the appointment's
  `(start_time, end_time)` is excluded only when `google_event_id is not None` (its own event).
- `poll(database_url, reader, now) -> BusyTimePoll` — load Booked upcoming; 
  `busy = reader(now, now + BUSY_WINDOW)`; `None` → `read_failed=True`, cache untouched
  (R-INT-7 fallback); else `busy_cache.put(busy, now)`, `flag_affected`, `mark_flagged` each ref in
  its own transaction, return counts.

`app/service/settings.py` (new)
- `list_flagged_appointments(database_url, now) -> list[Appointment]` — `load_flagged_upcoming`.

`app/jobs/busy_time.py` (new)
- `BusyReaderFactory = Callable[[], BusyReader]`; module `_busy_reader_factory`;
  `register_busy_reader_factory(factory) -> None`.
- `make_busy_reader_factory(*, database_url, encryption_key, client_id, client_secret) ->
  BusyReaderFactory` — `load_google_credentials`; `None` (not connected) → a reader always returning
  `None` (no network). Else `refresh_access_token` once, close over `calendar_id`+token: `freebusy`
  → `[BusyInterval(start, end), …]`, exception → `None`.
- `run(database_url, now) -> BusyTimePoll` — `new_trace()`, advisory lock `busy_time` (P7); busy →
  log "skipped", all-zero `BusyTimePoll()`; else `poll(database_url, _busy_reader_factory(), now)` +
  one `info` line.

`app/jobs/wiring.py` — in `register_senders`, add
`busy_time.register_busy_reader_factory(busy_time.make_busy_reader_factory(database_url=…,
encryption_key=…, client_id=…, client_secret=…))`.

`app/jobs/scheduler.py` — append `Job("busy_time", busy_time.run, interval=timedelta(minutes=5))`.

`app/mapping/web_ui.py` (new)
- `to_flagged_appointments_view(*, appointments, timezone: str) -> dict` — EX-WEB-4 byte-for-byte;
  `appointments` are `model_dump()` dicts. Output `{"flaggedAppointments": [{"name", "phone",
  "email", "dateTime"}, …]}`; `phone` renders `""` when `None`; `dateTime` =
  `f"{local:%A} {local.day} {local:%B}, {local:%H:%M}"`.

`app/api/owner_settings.py` (new route)
- `GET /ui/api/settings/flagged` — owner-only (`require_role("owner")`, 401 without session); returns
  `to_flagged_appointments_view` over `list_flagged_appointments` with the timezone from
  `slot_list.get_settings`.

`web/src/screens/OwnerSettings.tsx` — when `flaggedCount > 0`, `bffGet("/settings/flagged")` and
render each `{name, phone, email, dateTime}` plus "Your calendar changed after these were booked.
Call the customer, or delete the event to cancel."; "Nothing to check." at 0.

## Files to change

- `app/repository/appointments.py` — `load_booked_for_flagging`, `mark_flagged`.
- `app/repository/owner_settings.py` — `load_flagged_upcoming`.
- `app/service/busy_time.py` — new: `flag_affected`, `poll`.
- `app/service/settings.py` — `list_flagged_appointments`.
- `app/jobs/busy_time.py` — new: `run`, `register_*`, `make_busy_reader_factory`.
- `app/jobs/wiring.py` — register the busy reader factory.
- `app/jobs/scheduler.py` — register the 5-minute job.
- `app/mapping/web_ui.py` — `to_flagged_appointments_view` (EX-WEB-4).
- `app/api/owner_settings.py` — `GET /ui/api/settings/flagged`.
- `web/src/screens/OwnerSettings.tsx` — fetch + render the list.

Test files (no step): `tests/test_busy_time_service.py` (new), `tests/test_busy_time_job.py` (new),
`tests/test_flagged_appointments_api.py` (new), `tests/test_repository_appointments.py`,
`tests/test_jobs_wiring.py`, `tests/test_scheduler.py`, `web/src/screens/OwnerSettings.test.tsx`.

## Size

Files: 16 (10 source + 6 test) · Diff lines: ~440

## Steps

```yaml
- id: S1
  title: Flagging repository and service
  depends_on: []
  files: [app/repository/appointments.py, app/service/busy_time.py]
  done_when: >-
    poll with an injected reader flags a Booked appointment overlapped by a foreign interval and
    leaves an appointment whose only overlap is its own synced event unflagged; a None reader leaves
    cache and flags untouched with read_failed=True; flag_affected excludes the own event only when
    google_event_id is set — all against Postgres.
- id: S2
  title: Busy-time job, wiring and scheduler registration
  depends_on: [S1]
  files: [app/jobs/busy_time.py, app/jobs/wiring.py, app/jobs/scheduler.py]
  done_when: >-
    run delegates to poll under the busy_time lock (all-zero when skipped); make_busy_reader_factory
    yields an always-None reader when not connected and maps scripted freebusy to cache BusyIntervals
    with one token refresh; REGISTERED_JOBS gains ("busy_time", 5 min) and register_senders registers
    the factory.
- id: S3
  title: Flagged list — read, mapping and BFF endpoint
  depends_on: []
  files: [app/repository/owner_settings.py, app/service/settings.py, app/mapping/web_ui.py,
    app/api/owner_settings.py]
  done_when: >-
    GET /ui/api/settings/flagged (owner session) returns EX-WEB-4 with each flagged upcoming
    appointment's name, phone, email and local dateTime (empty list when none; 401 without a
    session); to_flagged_appointments_view maps the EX-WEB-4 input byte-for-byte.
- id: S4
  title: Render the flagged list on O2
  depends_on: [S3]
  files: [web/src/screens/OwnerSettings.tsx]
  done_when: >-
    OwnerSettings fetches /settings/flagged when flaggedCount > 0 and renders each row's name, phone,
    email and dateTime plus the note; "Nothing to check." remains at 0 — provable by
    OwnerSettings.test.tsx with bffGet mocked.
```

## Acceptance criteria

1. **UC-005.AC5** — Given 2 Booked appointments on Friday afternoon, when the owner blocks that
   Friday so the time is no longer available, both appointments stay `Booked` (never `Cancelled`),
   no cancellation email is sent, their `flagged` becomes true, and the owner is shown a list of the
   2 affected appointments, each with the customer's name, phone, email and the appointment's date
   and time.

## Test plan

- `test_busy_time_service.py::test_poll_flags_two_overlapped_and_sends_nothing`
  (`@pytest.mark.req("UC-005.AC5")`): 2 Booked appointments + one outside; one busy span over the
  first two → both `flagged`, third not, all `status='Booked'`, no `email_log`/outbox email rows.
- `test_busy_time_service.py::test_own_event_interval_does_not_flag` (`UC-005.AC5`): a Synced
  appointment whose only busy interval equals its own `[start,end]` is not flagged; the same interval
  flags a `google_event_id`-`NULL` appointment.
- `test_busy_time_service.py::test_read_failure_keeps_cache_and_flags` (plain/P7): `None` reader →
  `read_failed=True`, cache unchanged, nothing flagged.
- `test_busy_time_job.py::test_run_takes_lock_and_skips` (`P7`) and `::test_run_flags_via_factory`
  (`P7`, `UC-005.AC5`): locked → all-zero; unheld → scripted factory flags and refreshes the cache.
- `test_busy_time_job.py::{test_factory_not_connected_is_none_reader,test_factory_maps_freebusy}`
  (plain): not connected → always-`None` (no network); else one refresh, `freebusy` → cache
  `BusyInterval`s.
- `test_flagged_appointments_api.py::test_flagged_list_requires_owner`,
  `::test_flagged_list_returns_two_appointments` (`UC-005.AC5`, `EX-WEB-4`): 401 without session; with
  one, both flagged appointments return `name`/`phone`/`email`/`dateTime` in the business time zone.
- EX-WEB-4 byte-for-byte — auto-covered by `tests/test_consumer_examples.py` once the mapping exists.
- `test_repository_appointments.py` (extend): `load_booked_for_flagging` filters Booked
  `start_time >= now` in reference order; `mark_flagged` flips only `flagged`.
- `test_scheduler.py::test_ac4_registered_jobs_names_and_schedules` (`P7`): job list becomes
  `["outbox","daily_update","retention","event_status","busy_time","reminder"]`, `busy_time` at
  `interval=timedelta(minutes=5)`.
- `test_jobs_wiring.py` (extend): `register_senders` sets `busy_time._busy_reader_factory`.
- `web/src/screens/OwnerSettings.test.tsx` (`[UC-005.AC5]`): `flaggedCount: 2` + mocked
  `/settings/flagged` → both rows' name/phone/email/dateTime render; `flaggedCount: 0` → "Nothing to
  check." and no flag-route call.

## Risks and assumptions

- **Own-event exclusion is by interval equality, anchored on `google_event_id`.** `freebusy` returns
  no event id, so the appointment's own event is the interval exactly equal to its `(start_time,
  end_time)` (the event is created from exactly those instants, EX-GCAL-1); the exclusion applies
  only when `google_event_id` is set (Synced). Edge: an owner block exactly equal to the slot is
  indistinguishable from the own event and would not flag that Synced appointment; the AC's
  "blocks that Friday" (a larger span) is unaffected.
- **The flag is never cleared here.** `mark_flagged` only sets true; later calendar changes don't
  un-flag (overview assumption; S-016's `mark_cancelled` leaves `flagged`). The list grows until the
  owner resolves it.
- **Cache stays process-local (R-SRC-4 / single replica).** A failed read keeps the old stamp so
  slots still filter (R-INT-7); the 30-day window covers every upcoming appointment (INV-2 caps
  `start_time` at `now + 30 days`; the exact boundary is exclusive — negligible).
- **No cancellation email exists to suppress** — the flag path writes no outbox rows, so "no email"
  is proven by asserting `email_log`/outbox stay empty, not by branching.
- **Flagging is idempotent per item (P7).** Setting an already-flagged row is a no-op; `flagged`
  counts current overlaps, not only first-time flags.
- **No new config, migration, dependency or `.importlinter` change** — reuses `Settings.google_*`,
  `encryption_key`, the busy cache and the existing jobs→service/integrations layering.

Status chosen: ready.