Status: ready

Use case: UC-001
Criteria: UC-001.AC7, UC-001.AC9, UC-001.AC13, UC-001.AC14
Pattern: P2
Spec impact: none

## Summary
Add the booking command (P2): re-check the slot is still free (INV-1 portal + Google busy), save it
as Booked with a unique `APT-` reference, enforce the 2-upcoming-per-email limit (INV-3), and write
the confirmation-email and Google-event outbox rows in the same transaction. Add
`POST /ui/api/bookings` (EX-WEB-3/2/8/9; `captchaToken` accepted and ignored), the 3-second free/busy
re-check with cache fallback (AC9), and drop booked slots from the slot list. Server-side only.

## Interfaces

**BFF route (server-side; the web half is S-026).** `POST /ui/api/bookings` — body
`{"name": str, "email": str, "phone": str|null, "note": str|null, "reminder":
"15_min"|"1_hour"|"24_hours"|"none", "slot": "<RFC3339 UTC start>", "captchaToken": str|null}`.
`captchaToken` is parsed and ignored. Responses:
- `201` → `{"confirmation": {"reference", "dateTime", "cancelNote"}}` (EX-WEB-2: local dateTime,
  cancel note with business phone).
- `409` problem+json → EX-WEB-8 (`slot_taken`); `422` → EX-WEB-9 (`email_limit_reached`) or
  EX-WEB-6 field errors for invalid name/email/note. Error views carry `reference` = first 8 trace chars.

**Mappings (`app/mapping/web_ui.py`, pure, no DB/httpx/FastAPI):**
- `to_booking_command(*, name, email, phone, note, reminder, slot, slot_length_minutes=30) -> dict`
  (EX-WEB-3; `end_time = slot + slot_length_minutes`).
- `to_booking_confirmation_view(*, appointment, timezone, business_phone) -> dict` (EX-WEB-2).
- `to_booking_error_view(*, error, business_phone, trace_id) -> dict` (EX-WEB-8/9; `error` is
  `"slot_taken"` or `"email_limit_reached"`).

**Service command (`app/service/booking.py`):**
- `BookingCommand` (frozen): `customer_name, customer_email, customer_phone (str|None), note
  (str|None), reminder_choice (ReminderChoice), start_time (aware UTC)`.
- `book(database_url, command, now, *, busy=()) -> Appointment` where `busy` is a sequence of
  duck-typed `.start`/`.end` blocked intervals. Raises `SlotUnavailableError` (INV-2 window),
  `SlotTakenError` (INV-1 or Google overlap), `EmailLimitReachedError` (INV-3), or
  `BookingInvalidError` carrying `(field, code)` pairs for EX-WEB-6. Saves `status=Booked`,
  `reminder_status=Pending`, `google_sync_status=Pending`, `flagged=False`, `reference=APT-NNNN`,
  recomputes `end_time` from the settings slot length, and writes two outbox rows (both with
  `RetryPolicy(max_attempts=50, base_delay_seconds=60, cap_delay_seconds=1800)`, ~24 h backoff):
  - channel `email`, key `confirmation:{reference}`, payload `{"type":"confirmation",
    "appointment_reference":reference,"recipient":<email>,"scheduled_time":<now ISO>,
    "email": asdict(to_confirmation_email(...))}`;
  - channel `google_calendar`, key `reference`, payload
    `{"calendar_id":"primary","event": to_google_event(appointment)}`.

**Repository (`app/repository/appointments.py`):** `next_reference(conn)` → `"APT-0001"`;
`count_upcoming_booked(conn, email, now)` (case-insensitive, `status='Booked'`, `end_time > now`);
`has_booked_at(conn, start_time)`; `insert_appointment(conn, model)` (raises `AppointmentConflict`
on the INV-1 index clash); `load_booked_intervals(database_url, since, until)` for the slot list.

**Integration (`app/integrations/google_calendar.py`):**
`recheck_freebusy(*, calendar_id, access_token, time_min, time_max, cached,
timeout_seconds=3.0) -> list[BusyInterval]` — runs `freebusy` under an `httpx.Client(timeout=…)`;
on timeout/error, or with no calendar/token (Google not connected until S-014), returns `cached`.

## Files to change
- `migrations/versions/0004_appointment_reference_seq.py` — create `appointment_reference_seq`.
- `app/repository/appointments.py` — appointment row access + reference sequence (new).
- `app/mapping/web_ui.py` — `to_booking_command` / `to_booking_confirmation_view` /
  `to_booking_error_view`.
- `app/integrations/google_calendar.py` — `recheck_freebusy` (3 s timeout + cache fallback).
- `app/service/booking.py` — the `book` command (new).
- `app/api/web_bff.py` — `POST /ui/api/bookings`.
- `app/service/slot_list.py` — `list_slots` merges booked appointments into the busy filter.

Test files (no step): `tests/test_repository_appointments.py`, `tests/test_booking_service.py`,
`tests/test_booking_api.py` (new); `tests/test_web_ui_mapping.py`, `tests/test_google_calendar.py`,
`tests/test_slot_api.py` (extend).

## Size
Files: 12 (7 source + 5 test)
Diff lines: ~480

## Steps
```yaml
- id: S1
  title: Appointment repository and reference sequence
  depends_on: []
  files: [migrations/versions/0004_appointment_reference_seq.py, app/repository/appointments.py]
  done_when: next_reference returns APT-0001…; insert_appointment maps all stored columns and
    raises AppointmentConflict on a duplicate Booked start; count_upcoming_booked (case-insensitive,
    upcoming only), has_booked_at and load_booked_intervals pass their repository tests.
- id: S2
  title: Booking mappings (EX-WEB-2/3/8/9)
  depends_on: []
  files: [app/mapping/web_ui.py]
  done_when: to_booking_command emits EX-WEB-3 byte-for-byte (30-min default; dedicated test cites
    the id so the generic runner skips it), and to_booking_confirmation_view / to_booking_error_view
    emit the exact EX-WEB-2/8/9 payloads (reference = first 8 trace chars).
- id: S3
  title: Free/busy re-check with timeout fallback
  depends_on: []
  files: [app/integrations/google_calendar.py]
  done_when: recheck_freebusy returns cached intervals for a slow (>timeout) or failing freebusy and
    fresh intervals on a quick success; the AC9 test passes with a short injected timeout.
- id: S4
  title: Booking command service
  depends_on: [S1, S2]
  files: [app/service/booking.py]
  done_when: book() enforces INV-2/INV-3/INV-1 in order, saves a Booked appointment with a unique
    reference and correct UTC bounds (AC13), and writes both outbox rows with the ~24 h retry policy
    (AC14); service tests cover the email limit (AC7), slot-taken, and the server half of AC2/AC5.
- id: S5
  title: BFF booking route and booked-slot drop
  depends_on: [S2, S4]
  files: [app/api/web_bff.py, app/service/slot_list.py]
  done_when: POST /ui/api/bookings returns 201/409/422 with the exact EX-WEB-2/8/9 bodies, ignores
    captchaToken, and field-invalid input returns EX-WEB-6; GET /ui/api/slots no longer offers a
    booked slot.
```

## Acceptance criteria
1. **UC-001.AC7** — a third booking for an email with 2 upcoming Booked appointments is refused with
   the "phone the business" message; once one is cancelled or ended, a new booking succeeds.
2. **UC-001.AC9** — when the Google free/busy re-check exceeds 3 s, the cached (≤5 min) busy data is
   used and Confirm does not fail or block on the slow call.
3. **UC-001.AC13** — a booking for 10:00 local the day after a clock change is stored in UTC with the
   correct offset, and its confirmation email renders 10:00 local.
4. **UC-001.AC14** — a failing confirmation email is retried (24 h retry policy) and each failure is
   recorded in `email_log` without affecting the saved Booked appointment.
   (Server halves of UC-001.AC2/AC5 — saved as Booked, slot no longer offered, one winner — are proven
   here; S-026 delivers the two criteria end to end.)

## Test plan
- UC-001.AC7 — `test_booking_service.py` (`req("UC-001.AC7")`): 2 upcoming → third `book` raises
  `EmailLimitReachedError`; a Cancelled/past appointment frees a slot; `test_booking_api.py`: `POST`
  returns 422 with the EX-WEB-9 body.
- UC-001.AC9 — `test_google_calendar.py` (`req("UC-001.AC9")`): `recheck_freebusy` with a MockTransport
  handler sleeping past the client timeout returns cached; a fast success returns fresh; no
  calendar/token returns cached.
- UC-001.AC13 — `test_booking_service.py` (`req("UC-001.AC13")`): seed `America/New_York`, book the UTC
  instant for 10:00 on the Monday after the 2026 fall-back, assert `start_time`/`end_time` stored
  unchanged in UTC and `to_confirmation_email` shows "10:00".
- UC-001.AC14 — `test_booking_service.py` (`req("UC-001.AC14")`): `book` writes the `confirmation`
  outbox row (`max_attempts=50`/`base=60`/`cap=1800`); dispatch a failing sender and assert an
  `email_log` row appears `Failed` with increasing `attempts` while the appointment stays Booked.
- EX-WEB-2/3/8/9 — `test_web_ui_mapping.py` dedicated tests (each `req("EX-WEB-n")`).
- Booked-slot drop (server half of AC2/AC5) — `test_slot_api.py`: after a booking the slot leaves the
  list; two `book` calls for one slot produce one Booked row and one `SlotTakenError` (INV-1 index).

## Risks and assumptions
- `APT-NNNN` uses a Postgres sequence (a migration, like the outbox/sessions infrastructure tables) so
  references are sequential and unique; persistence.yaml needs no change (a sequence is not a stored
  column).
- The live Google re-check needs the OAuth token/calendar, which S-014 provides; `recheck_freebusy`
  short-circuits to `cached` with no calendar/token, so at S-010 the route passes `None`/`None` and the
  AC9 mechanism is proven at the integration layer (the 95th-percentile 2 s figure is S-020's load test).
- The `google_calendar` outbox row stays `pending` until S-011 registers its sender (the retry job fails
  an unregistered channel), so S-011 must register it before the retry job runs in production.
- No immediate `send_now` is added: the existing outbox retry job drains the due rows (≤1-minute email).
- Email matching for INV-3 is case-insensitive (`lower(customer_email)`), matching UC-007's search rule.

Status chosen: ready.