Status: ready

Use case: UC-001
Criteria: UC-001.AC6
Pattern: P1
Spec impact: none

## Summary
Build the P2 "Your details" screen and the two view-model mappings it renders from: the form
view `to_booking_form_view` (EX-WEB-7) and the shared field-error view `to_field_errors_view`
(EX-WEB-6). The form validates name/email/note length and format on the client (nothing is
saved), renders BFF field errors with `aria-describedby`, and wires the slot list so picking a
slot opens P2 for that slot (start/end carried in browser memory) with a way back to P1.

## Interfaces

Backend mappings (`app/mapping/web_ui.py`, extend — pure, no `app.service`/DB/httpx imports):

- `to_field_errors_view(errors) -> dict` (EX-WEB-6). `errors` is a sequence of `{field, code}`
  dicts; `field` is canonical (`customer_name` | `customer_email` | `note`), `code` is
  `length` | `invalid_email` | `too_long`. Returns `{"fieldErrors": {<form-field>: <message>}}`
  keyed by the form's field names, with the exact EX-WEB-6 messages:
  - `name`  → `"Enter a name of 2 to 100 characters."`
  - `email` → `"Enter a valid email address, like name@example.com."`
  - `note`  → `"Keep the note to 500 characters or fewer."`
  The three-field example maps byte-for-byte; unknown `(field, code)` pairs are skipped.

- `to_booking_form_view(*, slot, timezone: str) -> dict` (EX-WEB-7). `slot` is duck-typed
  (`.start_time`/`.end_time`, aware UTC). Returns
  `{"slot": "<ISO Z start>", "slotLabel": "<Weekday D Month>, HH:MM" (un-padded day, local
  in `timezone`)`, `"noteMaxLength": 500`,
  `"reminderOptions": [{"value":"15_min","label":"15 minutes before","default":true},
  {"value":"1_hour","label":"1 hour before","default":false},
  {"value":"24_hours","label":"24 hours before","default":false},
  {"value":"none","label":"No reminder","default":false}], "privacyNoticeUrl": "/privacy"}`.

- `to_slot_list_view` (EX-WEB-1/EX-WEB-5) gains an additive `slots` field per day so P1 can
  hand the chosen slot's UTC bounds to P2. A non-empty day becomes
  `{"date": "<Weekday D Month>", "times": ["HH:MM", ...], "slots": [{"start": "<ISO Z>",
  "end": "<ISO Z>"}, ...]}` with `slots` in the same order as `times` (parallel by index).
  `times` (display labels) is unchanged; the empty state (`days: []` + `noSlots`) is unchanged.

Backend endpoint (`app/api/web_bff.py`, extend the existing router — `app/main.py` already
wires it, so it is **not** touched):

- `GET /ui/api/booking-form?start=<ISO>&end=<ISO>` — parse `start`/`end` as RFC 3339 UTC
  instants (`Z` or `+00:00`), read the business time zone via `slot_list.get_settings(...)`,
  return `200` with `to_booking_form_view(Slot(start, end), timezone=...)`. Missing/invalid
  `start`/`end` → `422` problem+json; a missing settings row surfaces as the existing `500`
  (S-013 refines it).

Web:

- `web/src/lib/booking.ts` (new): module-level in-memory booking holder, never sent to the
  server before Confirm. `setSlot({start, end})`, `getSlot() -> {start,end} | null`,
  `setDetails({name,email,phone,note,reminder})`, `getDetails()`, `clearBooking()`. State is
  lost on reload (the "no chosen slot → back to P1" rule).

- `web/src/screens/BookingDetails.tsx` (new): the P2 screen. Renders an `<h1>` unconditionally
  (satisfies `App.test.tsx`'s placeholder-contract check). Reads `getSlot()`; if `null`,
  navigates to `/`. Otherwise fetches `bffGet<BookingFormView>("/booking-form?start=…&end=…")`
  and renders: "‹ Change time" link to `/`; the `slotLabel`; Name* / Email* (`type="email"`) /
  Phone (optional) / Note (optional, `maxLength` = `noteMaxLength`, live `N / 500` counter);
  the Reminder radio group (default the `default:true` option, i.e. `15_min`); the
  "We use your details only for this appointment." line + "Privacy notice" link
  (`privacyNoticeUrl`); a "Continue" button. On submit it validates client-side and, when
  valid, `setDetails(...)` and navigates to `/book/review` (P3, an S-010 placeholder).

- Client validation (exact strings shared with EX-WEB-6): name trimmed, required, 2–100 chars;
  email required and valid per the HTML5 `type="email"` grammar; note ≤ 500 chars. A violated
  field shows its message under the field, `aria-invalid="true"`, the message linked with
  `aria-describedby`, focus moved to the first error; nothing is saved/sent (no `bffPost`).
  `BffError.fieldErrors` (`{name?, email?, note?}`) are rendered the same way.

- `web/src/screens/SlotList.tsx` (extend): each slot button's `onClick` → `setSlot({start, end})`
  (from the day's parallel `slots[i]`) then navigate to `/book/details`.

- `web/src/App.tsx` (one-line change): route `/book/details` to `<BookingDetails />` instead of
  the `ScreenPlaceholder`.

## Files to change
- `app/mapping/web_ui.py` — add `to_field_errors_view`, `to_booking_form_view`; add per-day
  `slots` (ISO `start`/`end`) to `to_slot_list_view`.
- `app/api/web_bff.py` — add `GET /ui/api/booking-form`.
- `web/src/lib/booking.ts` — in-memory slot/details holder (new).
- `web/src/screens/BookingDetails.tsx` — P2 screen (new).
- `web/src/App.tsx` — route `/book/details` to `BookingDetails`.
- `web/src/screens/SlotList.tsx` — wire slot buttons (carry `start`/`end`) to navigate.

Test files (no step): `tests/test_web_ui_mapping.py` (extend), `tests/test_slot_api.py`
(extend), `web/src/screens/BookingDetails.test.tsx` (new), `web/src/screens/SlotList.test.tsx`
(extend).

## Size
Files: 10 (6 source + 4 test)
Diff lines: ~400 (the additive `slots` field also forces updating the existing EX-WEB-1/EX-WEB-5
mapping tests and the slot-API exact-key assertion).

## Steps
```yaml
- id: S1
  title: Form and field-error view mappings (EX-WEB-6 / EX-WEB-7) + slot-list start/end
  depends_on: []
  files: [app/mapping/web_ui.py]
  done_when: to_field_errors_view maps the three EX-WEB-6 errors to the exact fieldErrors;
    to_booking_form_view returns slotLabel (un-padded day, local HH:MM) + noteMaxLength +
    reminderOptions + privacyNoticeUrl for a pinned slot+timezone; to_slot_list_view emits the
    parallel per-day slots (ISO start/end) without changing times; dedicated tests cite the
    EX-WEB-6/EX-WEB-7/EX-WEB-1 ids so the generic example runner skips them.
- id: S2
  title: Booking-form BFF endpoint
  depends_on: [S1]
  files: [app/api/web_bff.py]
  done_when: GET /ui/api/booking-form returns 200 EX-WEB-7 for valid start/end (seeded settings
    row), 422 for a missing/invalid slot; the slot-list endpoint tests updated for the slots key.
- id: S3
  title: P2 screen, route and in-memory booking state
  depends_on: [S2]
  files: [web/src/lib/booking.ts, web/src/screens/BookingDetails.tsx, web/src/App.tsx]
  done_when: BookingDetails renders the EX-WEB-7 form (reminder default 15_min, 0/500 counter,
    privacy link), validates name/email/note on Continue with the exact EX-WEB-6 messages +
    aria-describedby + focus, never saves, and navigates to /book/review only when valid;
    redirects to / without a slot; BookingDetails.test.tsx passes [UC-001.AC6].
- id: S4
  title: Wire the slot list to P2
  depends_on: [S3]
  files: [web/src/screens/SlotList.tsx]
  done_when: clicking a slot stores its start/end and shows P2; SlotList.test.tsx passes the
    navigation test (and the existing render tests with the added slots field).
```

## Acceptance criteria
1. **UC-001.AC6** — on the P2 booking form, a missing name, a name shorter than 2 or longer
   than 100 characters, an invalid email, or a note longer than 500 characters shows the
   EX-WEB-6 message at the field concerned (marked invalid, `aria-describedby`, focus on the
   first error), and nothing is saved, emailed or sent to Google (no POST/Continue navigation).
   This also pins that the client messages equal EX-WEB-6's, and that the form view model is
   EX-WEB-7 (reminder default `15_min`, `noteMaxLength` 500, privacy-notice link).

## Test plan
- UC-001.AC6 — `web/src/screens/BookingDetails.test.tsx` with `[UC-001.AC6]` in the title:
  one test per invalid input (name missing/<2/>100, invalid email, note >500) asserting the
  message text under the right field, `aria-invalid`/`aria-describedby`, focus, and that no
  save/navigation happens; one happy-path test asserting valid input navigates to
  `/book/review` with the details stored.
- EX-WEB-6 — `tests/test_web_ui_mapping.py::test_ex_web_6_field_errors`
  (`@pytest.mark.req("EX-WEB-6")`), pins the three messages byte-for-byte.
- EX-WEB-7 — `tests/test_web_ui_mapping.py::test_ex_web_7_booking_form`
  (`@pytest.mark.req("EX-WEB-7")`), pins slotLabel ("Tuesday 1 December, 09:00" for
  `2026-12-01T08:00Z`/Amsterdam), `slot`, `noteMaxLength`, `reminderOptions`, `privacyNoticeUrl`.
- Endpoint — `tests/test_slot_api.py` (extend): `GET /ui/api/booking-form` 200 + body shape,
  and the 422 guard; the existing `test_slots_returns_200_with_mapped_days` exact-key assertion
  is updated to `{"date", "times", "slots"}`.
- Slot wiring — `web/src/screens/SlotList.test.tsx` (extend): clicking a slot calls
  `setSlot({start, end})` and navigates to `/book/details`.

## Risks and assumptions
- `times`/`slots` are parallel by index (both chronological). The additive `slots` key means the
  existing EX-WEB-1/EX-WEB-5 mapping tests and the slot-API `set(day)` assertion must be updated
  — the unavoidable cost of "start/end carried through" from P1.
- "Valid email" is not given a regex by the specs (EX-WEB-6 fixes only the message + code
  `invalid_email`); the plan uses the browser-native HTML5 `type="email"` grammar as the check.
- EX-WEB-6/EX-WEB-7 example outputs are illustrative for datetimes (2026-12-01 is a Tuesday,
  `08:00Z` is `09:00` Amsterdam); dedicated tests cite the ids so the generic
  `test_consumer_examples.py` skips them and pins the real conversion.
- `slotLabel` needs the business time zone, so the endpoint reuses `slot_list.get_settings`
  (same 500-on-missing behaviour as `/slots`); the reminder options and `noteMaxLength` are
  constants in the mapping.
- The field-error strings are duplicated (TS + Python) and must stay identical to EX-WEB-6; the
  mapping and web tests pin both ends.
- P3 stays a `ScreenPlaceholder` until S-010 (which reads `getSlot()`/`getDetails()`). S-013 runs
  in parallel: this plan leaves `app/main.py` untouched, changes `web/src/App.tsx` by one line,
  and adds one additive BFF route.

Status chosen: ready.