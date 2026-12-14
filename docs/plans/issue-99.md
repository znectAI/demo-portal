Status: ready

Use case: UC-001
Criteria: UC-001.AC1, UC-001.AC4, UC-001.AC10, UC-001.AC11
Pattern: P1
Spec impact: none

## Summary
Give each day in the P1 slot list its business-local calendar date as data: `to_slot_list_view`
now emits a `day` (`YYYY-MM-DD`) beside the existing `date` label, and the booking calendar
places days by that `day` instead of parsing the English label and guessing the year. The
mapping example EX-WEB-1 is retired in favour of EX-WEB-22; label text, times, slots, time
zone rules, the empty state (EX-WEB-5) and the look of P1 do not change.

## Interfaces
These are the surfaces the tests below are written against.

- `app.mapping.web_ui.to_slot_list_view(slots, *, timezone: str, business_phone: str | None = None) -> dict`
  — signature unchanged. Each element of `days` now carries a leading `day` key, the
  business-local date of the grouped day as a zero-padded `YYYY-MM-DD` (e.g. `"2026-12-01"`),
  computed with `date.isoformat()` on the already-grouped local day, alongside the unchanged
  `date`, `times` and `slots`. The empty state `{"days": [], "noSlots": {...}}` is unchanged.
  Byte-for-byte for EX-WEB-22:
  `{"days": [{"day": "2026-12-01", "date": "Tuesday 1 December", "times": ["09:00"],
   "slots": [{"start": "2026-12-01T14:00:00Z", "end": "2026-12-01T14:30:00Z"}]}]}`.

- `web/src/lib/calendar.ts`
  - `export interface AvailableDay { day: string; dateLabel: string; times: string[];
    slots: { start: string; end: string }[] }` — `day` is the API's `YYYY-MM-DD`; `slots` is IP 1.
  - `export function dayKey(day: AvailableDay): string` — returns `day.day` unchanged.
  - `export function dayCounts(days: AvailableDay[]): Map<string, number>` — unchanged semantics,
    keyed by `day.day`.
  - `export function windowMonths(days: AvailableDay[]): { first: { y: number; m: number };
    last: { y: number; m: number } }` — unchanged result, parsed from `day.day`.
  - Deleted: label parsing (`parseDateLabel`, `MONTH_NAMES`), the year-guessing loop around
    `slots[0].start`, and `pad` (nothing is derived from `dateLabel` or `slots` any more).

- `web/src/screens/SlotList.tsx` — `SlotListView.days[i]` gains `day: string`; the `Picker`
  maps `day.day` into `AvailableDay.day` and builds its day→view map with the same key (the
  key the `Calendar` component already renders as `YYYY-MM-DD`).

## Files to change
Source:
- `app/mapping/web_ui.py` — `to_slot_list_view` adds `"day": <local date>.isoformat()` to each
  day; docstring "EX-WEB-1 / EX-WEB-5" → "EX-WEB-22 / EX-WEB-5".
- `app/api/web_bff.py` — module docstring cites EX-WEB-1 → EX-WEB-22.
- `web/src/lib/calendar.ts` — `AvailableDay.day`, `dayKey` returns `day.day`, drop label
  parsing and year guessing.
- `web/src/screens/SlotList.tsx` — `SlotListView` gains `day`; `Picker` keys by `day.day`;
  comments citing EX-WEB-1 → EX-WEB-22.
- `web/src/lib/booking.ts` — comment citing EX-WEB-1 → EX-WEB-22.

Tests:
- `tests/test_web_ui_mapping.py` — the three `EX-WEB-1` tests move to `EX-WEB-22` and assert
  the `day` field; the first reproduces EX-WEB-22 byte-for-byte (`America/New_York`, `14:00Z`).
- `tests/test_slot_api.py` — `EX-WEB-1` marker → `EX-WEB-22`; `days[i]` now equals
  `{"day", "date", "times", "slots"}` and `day` matches `YYYY-MM-DD`; docstring updated.
- `tests/test_consumer_examples.py` — `_load_examples` skips blocks with a `retired` key, so
  the retired EX-WEB-1 is not run (its output no longer matches the mapping).
- `web/src/lib/calendar.test.ts` — rewritten against `day`: `dayKey` returns `day`, and the
  year-boundary cases become `day` values; label-parsing and year-guess tests are deleted.
- `web/src/screens/SlotList.test.tsx` — `SlotListResponse` and `DAYS` gain `day`; assertions
  unchanged (they test rendered names and UTC bounds, not the year guess).

## Size
Files: 10 (5 source, 5 test)
Diff lines: ~160 added and changed combined (calendar.ts sheds its year-guess logic; most of
the rest is small additive edits and test adjustments)

## Steps
```yaml
- id: S1
  title: Add `day` to the slot-list view model
  depends_on: []
  files: [app/mapping/web_ui.py, app/api/web_bff.py]
  done_when: >
    Run the backend suite: the three re-pointed EX-WEB-22 mapping tests and the slot-list API
    tests pass (each day carries `day` of format YYYY-MM-DD), the generic consumer-example
    runner skips retired EX-WEB-1, and the web suite still passes untouched (it ignores `day`).
- id: S2
  title: Place calendar days by `day` instead of parsing the label
  depends_on: [S1]
  files: [web/src/lib/calendar.ts, web/src/screens/SlotList.tsx, web/src/lib/booking.ts]
  done_when: >
    Run the web suite: calendar.test.ts and SlotList.test.tsx pass with `AvailableDay.day` as
    the sole source of the day key, no label parsing or year guessing remains in calendar.ts,
    and the full backend + web suites are green with no test citing EX-WEB-1.
```

## Acceptance criteria
- **UC-001.AC1** — `GET /ui/api/slots` groups slots by business-local day as before, and each
  offered day now carries `day` (`YYYY-MM-DD`, EX-WEB-22) beside its `date` label, `times` and
  `slots`; the P1 calendar places a day and reveals its times from `day` alone, never from the
  `date` label or guessed year.
- **UC-001.AC4** — the owner's Google busy times still filter the offered slots exactly as
  before; the added `day` field changes nothing about which 14:00/14:30 slots appear.
- **UC-001.AC10** — the 2-hour / 30-day window is unchanged, and `day` is the true
  business-local date of each offered day (the last offered day is today + 30 days; day 31 is
  not offered).
- **UC-001.AC11** — the empty state (EX-WEB-5) is unchanged: `days: []` with the `noSlots`
  message and business phone, and no `day` key is invented for an empty list.
- **EX-WEB-22 / EX-WEB-1** — `to_slot_list_view` matches EX-WEB-22 byte-for-byte; EX-WEB-1 is
  retired (`retired: Superseded by EX-WEB-22 (CR-6)`), no test cites it, and the generic
  consumer-example runner skips retired examples.

## Test plan
- **UC-001.AC1** — `tests/test_web_ui_mapping.py` (EX-WEB-22: `day: "2026-12-01"`, grouping
  across local days, `slots` parallel to sorted `times`); `web/src/lib/calendar.test.ts`
  (`dayKey` = `day`, `dayCounts`, `windowMonths`, year-boundary days carried in `day`);
  `web/src/screens/SlotList.test.tsx` (dots/chosen-day times rendered from the `day`-carrying
  view model).
- **UC-001.AC4** — `tests/test_slot_api.py` busy-filter test (unchanged assertions; `day` on
  the filtered days still matches its local date); `tests/test_slot_list.py` service tests.
- **UC-001.AC10** — `tests/test_slot_list.py` cutoff/cap tests (unchanged); `tests/test_slot_api.py`
  asserts every `day` is `YYYY-MM-DD`.
- **UC-001.AC11** — `tests/test_slot_api.py` empty-state test (`days: []`, `noSlots`, unchanged)
  and `web/src/screens/SlotList.test.tsx` empty-state render.
- **EX-WEB-22 / EX-WEB-1** — `tests/test_web_ui_mapping.py` byte-for-byte EX-WEB-22 test;
  `tests/test_consumer_examples.py` no longer runs retired EX-WEB-1.

## Risks and assumptions
- Assumed the backend `day` key (`%Y-%m-%d` via `date.isoformat()`) exactly matches the
  `YYYY-MM-DD` key the `Calendar` component already renders, so `dayCounts`/`windowMonths`
  keys and the calendar keys stay in agreement. (Both zero-pad; the two formats are identical.)
- The `Calendar` component itself and its test are unchanged — it already consumes
  `YYYY-MM-DD` keys and the counts map.
- Changing the generic consumer-example runner to skip retired examples is the only way to keep
  retired EX-WEB-1 (whose expected output lacks `day`) from colliding with the new mapping; the
  spec checker already treats retired examples the same way when checking traceability.
- No spec files change; the signed `specs/architecture/consumers/web-ui.md` and `specs/plan.yaml`
  (S-008 → EX-WEB-22) are already on this branch.

Status chosen: ready.