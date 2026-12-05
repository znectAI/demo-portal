Status: ready

Use case: UC-001
Criteria: UC-001.AC1, UC-001.AC4, UC-001.AC10, UC-001.AC11
Pattern: P1
Spec impact: none

## Summary
Add the slot-list service (P1): compute the hour/half-hour slot grid from the business time
zone and slot length (settings read from the S-003 `settings` table), limited to the moving
2-hour/30-day window (INV-2), filtered against Google busy intervals held in a new 5-minute
in-memory cache (store + TTL, R-SRC-4; S-015 refreshes it, S-010 falls back to it). Expose it
as `GET /ui/api/slots`, map it with `to_slot_list_view` (EX-WEB-1 / EX-WEB-5), and render the P1
screen in the React app. The DST-aware local→UTC conversion lives here as the single reusable
helper.

## Interfaces

`app/service/times.py` (new): `local_to_utc(naive: datetime, timezone: str) -> datetime` —
treat a naive local datetime as `timezone`, return the aware UTC equivalent. DST-aware; the one
conversion S-010 and later surfaces reuse.

`app/service/busy_cache.py` (new, service layer — no `httpx`/`integrations` import):
`@dataclass(frozen=True) class BusyInterval` (`start`, `end`, UTC-aware); `BUSY_CACHE_TTL =
timedelta(minutes=5)`; `class BusyTimeCache` with `get(now) -> list[BusyInterval] | None` (fresh
when `now - stamped < TTL`, else `None`), `put(intervals, now)`, `clear()`; module-level
singleton `busy_cache = BusyTimeCache()` shared by the slot list, S-010's fallback and S-015's
refresh.

`app/repository/settings.py` (new): `load_settings(conn: Connection) -> Settings | None` — read
the single `settings` row via `settings_from_row`.

`app/service/slot_list.py` (new):
- `@dataclass(frozen=True) class Slot`: `start_time`, `end_time` (UTC-aware).
- `class SettingsNotFound(Exception)`; `get_settings(database_url) -> Settings` (via
  `db.transaction` + `load_settings`, raises `SettingsNotFound` if absent).
- `compute_slots(*, timezone, slot_length_minutes, now, busy: Sequence[BusyInterval] = ()) ->
  list[Slot]` — pure. Local `now`; earliest = `now + 2h` rounded up to the next hour/half-hour;
  latest = `now + 30 days` (start boundary only, INV-2). Candidates every 30 min (R-RULE-2 grid),
  each `[start, start + slot]`, converted to UTC via `local_to_utc`; drop any slot overlapping a
  busy interval (`slot.start < b.end and slot.end > b.start`). Working hours/breaks/blocked dates
  arrive as busy intervals (C-2) — no separate source. Chronological order.
- `list_slots(database_url, now, busy=()) -> list[Slot]` — `get_settings` then `compute_slots`.

`app/mapping/web_ui.py` (extend): `to_slot_list_view(slots, *, timezone: str,
business_phone: str | None = None) -> dict` — slots expose `.start_time`/`.end_time` (aware UTC).
Group by local date in `timezone`; return `{"days": [{"date": f"{local:%A} {local.day} {local:%B}",
"times": ["%H:%M", …]}, …]}` ascending, times chronological. When `slots` is empty return
`{"days": [], "noSlots": {"message": "There are no free times in the next 30 days.",
"businessPhone": business_phone}}` (no `noSlots` key when non-empty). Duck-typed slots; does not
import `app.service`.

`app/api/web_bff.py` (new) + `app/main.py` (wire): `create_web_bff_router(settings)`; `GET
/ui/api/slots` → `200` via `now = datetime.now(UTC)`; `s = slot_list.get_settings(...)`;
`busy = busy_cache.get(now) or []`; `slot_list.compute_slots(...)`; `to_slot_list_view(...)`.
Missing settings → unhandled → existing 500 handler (refined in S-013).

Web (P1): `web/src/screens/SlotList.tsx` — `bffGet<SlotListView>("/slots")`; loading
"Finding free times…", grouped day/time buttons (accessible name "…, HH:MM"), empty state
"There are no free times in the next 30 days. Please call <businessPhone>" (EX-WEB-5).
`web/src/App.tsx` routes `/` to `<SlotList />`.

## Files to change
- `app/service/times.py` — `local_to_utc` (new).
- `app/service/busy_cache.py` — `BusyInterval`, `BusyTimeCache`, `busy_cache` singleton (new).
- `app/repository/settings.py` — `load_settings` (new).
- `app/service/slot_list.py` — `Slot`, `SettingsNotFound`, `get_settings`, `compute_slots`,
  `list_slots` (new).
- `app/mapping/web_ui.py` — add `to_slot_list_view` (EX-WEB-1 / EX-WEB-5).
- `app/api/web_bff.py` — `GET /ui/api/slots` (new).
- `app/main.py` — wire `create_web_bff_router` under `/ui/api`.
- `web/src/screens/SlotList.tsx` — P1 screen (new).
- `web/src/App.tsx` — route `/` to `SlotList`.

Test files (no step): `tests/test_slot_list.py`, `tests/test_slot_api.py`,
`tests/test_web_ui_mapping.py` (extend), `web/src/screens/SlotList.test.tsx`.

## Size
Files: 13 (9 source + 4 test)
Diff lines: ~490

## Steps
```yaml
- id: S1
  title: DST conversion and busy-time cache
  depends_on: []
  files: [app/service/times.py, app/service/busy_cache.py]
  done_when: local_to_utc converts across a DST boundary; BusyTimeCache returns intervals while
    fresh and None after 5 minutes, put/clear work, and the singleton is shared.
- id: S2
  title: Settings read and slot computation
  depends_on: [S1]
  files: [app/repository/settings.py, app/service/slot_list.py]
  done_when: get_settings reads the seeded settings row (raises SettingsNotFound when absent);
    compute_slots meets the AC1/AC4/AC10 boundaries at a fixed now (10:00 first/earliest slot,
    2-hour cutoff, 30-day cap, busy overlap + blocked-date filtering).
- id: S3
  title: Slot-list view mapping (EX-WEB-1 / EX-WEB-5)
  depends_on: [S2]
  files: [app/mapping/web_ui.py]
  done_when: to_slot_list_view groups slots by local day with "Weekday D Month" + local HH:MM,
    and returns the EX-WEB-5 empty state (noSlots.message + businessPhone); its dedicated tests
    cite EX-WEB-1/EX-WEB-5 so the generic example runner skips the illustrative examples.
- id: S4
  title: BFF endpoint and wiring
  depends_on: [S3]
  files: [app/api/web_bff.py, app/main.py]
  done_when: GET /ui/api/slots returns 200 with the mapped view model from a seeded settings row
    and busy cache, and the empty case returns days:[] + noSlots.
- id: S5
  title: P1 screen (web)
  depends_on: [S4]
  files: [web/src/screens/SlotList.tsx, web/src/App.tsx]
  done_when: P1 renders the grouped day/time buttons and the EX-WEB-5 empty state with the phone
    number from /slots; SlotList.test.tsx passes [UC-001.AC1]/[UC-001.AC11].
```

## Acceptance criteria
1. **UC-001.AC1** — at Monday 08:00 local (working hours 09:00–17:00 as busy intervals, slot 30,
   no other busy) the first slot is Monday 10:00; every slot starts on the hour/half hour; the
   mapping groups by local day and the last day is within `now + 30 days`.
2. **UC-001.AC4** — a busy Tue 14:00–15:00 interval omits 14:00 and 14:30; the "free"-event case
   (no busy interval) keeps both offered.
3. **UC-001.AC10** — at 10:00, 12:00 offered and 11:30 not; last day = `now + 30 days`, day 31
   offers nothing; an all-day busy interval (blocked date) yields no slots that day.
4. **UC-001.AC11** — with busy covering the whole window, `compute_slots` returns `[]` and the
   mapping/`GET /ui/api/slots` return the empty state (message + business phone).

## Test plan
- UC-001.AC1 — `tests/test_slot_list.py::{test_first_slot_two_hours_from_open_grid_on_half_hour,
  test_slots_grouped_by_local_day_within_30_days}` (fixed `now`; `req("UC-001.AC1")`).
- UC-001.AC4 — `test_busy_interval_hides_14_00_and_14_30`, `test_free_event_keeps_slots_offered`
  (`req("UC-001.AC4")`).
- UC-001.AC10 — `test_two_hour_cutoff_and_thirty_day_cap`, `test_blocked_date_has_no_slots`
  (`req("UC-001.AC10")`).
- UC-001.AC11 — `test_empty_state_message_and_phone` (mapping, `req("UC-001.AC11")`) and
  `tests/test_slot_api.py::test_slots_empty_returns_no_slots_view` (HTTP).
- EX-WEB-1/EX-WEB-5 — `tests/test_web_ui_mapping.py` dedicated tests (`req("EX-WEB-1")` /
  `req("EX-WEB-5")`) so the generic runner skips the illustrative examples.
- Web — `web/src/screens/SlotList.test.tsx` with `[UC-001.AC1]` / `[UC-001.AC11]` in titles.

## Risks and assumptions
- EX-WEB-1/EX-WEB-5 example outputs are illustrative, not literal: under `Europe/Amsterdam` in
  December, `09:00Z` is `10:00` local and 2026-12-01 is a Tuesday. Dedicated mapping tests cite
  `EX-WEB-1`/`EX-WEB-5` so the generic `tests/test_consumer_examples.py` skips them, and pin the
  real conversion/grouping.
- "30 days ahead" = rolling `now + 30 days` on the slot **start** (INV-2 / R-RULE-4); AC10's
  "day 31 excluded" is pinned with a fixed `now`.
- The slot list reads busy intervals from the in-memory cache only; the Google free/busy read
  that fills it is S-015's poll (and S-010's fallback reads it). S-008 builds the store the later
  stories consume, so its tests seed `busy_cache` and the settings row directly (no connection
  exists until S-014).
- Portal-booked filtering (R-RULE-3) is deferred to S-010 (bookings + AC5's refresh); AC1/AC4/
  AC10/AC11 are all "no bookings", so S-008 filters busy intervals only. Working hours/blocks
  arrive as busy intervals (C-2), not computed here.
- The 45-minute slot length is accepted (half-hour grid, 15-min remainder) per the overview's
  slot-grid assumption; no AC exercises it. A missing settings row surfaces as a 500 today; S-013
  refines that.

Status chosen: ready.