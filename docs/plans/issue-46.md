Status: ready

Use case: UC-001
Criteria: UC-001.AC2, UC-001.AC5, UC-001.AC7, UC-001.AC9, UC-001.AC13, UC-001.AC14
Pattern: P2, P3
Spec impact: none

## Summary
Add the booking command service (`book`), the `POST /ui/api/booking` BFF route, and the P3
"Check and confirm" / P4 "Booked" screens. Confirm re-checks the slot (portal INV-1 + Google
free/busy with a 3-second timeout falling back to the 5-minute cache, UC-001.AC9), saves the
appointment as Booked with a sequential `APT-0001` reference, enforces the 2-upcoming-per-email
limit (INV-3), and enqueues the confirmation-email and Google-event outbox rows after commit.
The slot list gains the R-RULE-3 booked-slot exclusion deferred from S-008.

## Interfaces

**Repository — `app/repository/appointments.py` (new).** `conflict` exception `Conflict`.
- `next_reference(conn) -> str` — `SELECT nextval('appointments_reference_seq')` → `f"APT-{n:04d}"`.
- `insert_appointment(conn, appointment: Appointment) -> Appointment` — insert + return the row
  via `appointment_from_row`; propagates the INV-1 partial-unique-index violation as `Conflict`.
- `count_upcoming_booked(conn, email: str, now: datetime) -> int` — Booked, `lower(customer_email)=
  lower(email)`, `start_time >= now` (INV-3).
- `count_booked_at(conn, start_time: datetime) -> int` — Booked at `start_time` (INV-1 re-check).
- `load_booked_start_times(conn, now: datetime) -> list[datetime]` — Booked `start_time >= now`
  in the 30-day window, for the slot-list exclusion.

**Service — `app/service/booking.py` (new).**
- `@dataclass BookingCommand`: `customer_name, customer_email, customer_phone, note,
  reminder_choice (ReminderChoice), start_time, end_time` (UTC-aware).
- Exceptions: `SlotTaken`, `EmailLimitReached`, `BookingValidationError(errors: list[tuple[str,
  str]])` (canonical `(field, code)` = `customer_name/length`, `customer_email/invalid_email`,
  `note/too_long`).
- `book(database_url, command, *, now, freebusy_probe: Callable[[datetime, datetime],
  list[BusyInterval] | None], busy_cache) -> Appointment`:
  1 load settings (`slot_list.get_settings`); 2 validate name/email/note and `end == start +
  slot_length_minutes`; 3 `count_booked_at` → `SlotTaken`; 4 `freebusy_probe(start, end)` —
  `None` → fall back to `busy_cache.get(now)`; overlap → `SlotTaken`; 5 `count_upcoming_booked
  >= 2` → `EmailLimitReached`; 6 insert the Booked appointment (`status=Booked`,
  `reminder_status=Skipped` if `reminder_due_time <= now` else `Pending`, `created_at=now`,
  `google_sync_status=Pending`, `flagged=False`) in one transaction with two outbox rows; 7
  `outbox.send_now` the email row only; return the Appointment. INV-1 `Conflict` → `SlotTaken`.

Outbox rows (same transaction): confirmation email — channel `"email"`, idempotency key
`f"confirmation:{reference}"`, payload `{"type":"confirmation","appointment_reference":reference,
"recipient":email,"scheduled_time":"<now ISO Z>","email":{dataclasses.asdict(to_confirmation_email(
appointment, timezone, business_phone))}}`, `RetryPolicy(max_attempts=54)` (60 s→1800 s backoff
≈ 24 h, AC14); Google event — channel `"google_calendar"`, idempotency key `reference`, payload
`{"calendar_id":"primary","event":to_google_event(appointment)}`, same 24 h policy, left `pending`
for S-011 (no immediate send, no sender in S-010).

**Slot list — `app/service/slot_list.py` (extend).** `compute_slots(..., booked: Sequence[datetime]
= ())` drops any slot whose `start_time` is in `booked`; `list_slots(database_url, now, busy,
booked)` loads `booked` itself (passed via the BFF).

**Integrations — `app/integrations/google_calendar.py` (extend).**
- `freebusy_recheck(*, calendar_id, access_token, time_min, time_max, timeout_seconds: float = 3.0)
  -> list[BusyInterval]` — `httpx.Client(timeout=timeout_seconds)` → `freebusy` (owner of httpx,
  so the 3-second timeout stays in integrations).

**BFF — `app/api/web_bff.py` (extend).**
- `GET /ui/api/slots` — additionally loads `booked` start times and passes them, so a booked slot
  is no longer offered.
- `POST /ui/api/booking` — body `{"name","email","phone","note","reminder","slot","end",
  "captchaToken"}` (`slot`/`end` = UTC `Z` instants; `captchaToken` ignored here, verified in
  S-012). Maps via `to_booking_command`; `freebusy_probe` returns `None` when no connected
  calendar (S-014) else `freebusy_recheck`, catching `TemporaryFailure` → `None`.
  - `201` → `{"confirmation":{"reference":"APT-0001","dateTime":"<local>","cancelNote":"To cancel
    or change, please call <phone>"}}` (EX-WEB-2).
  - `422` field errors → `{"fieldErrors":{name?/email?/note?}}` (EX-WEB-6), media type
    problem+json; `422` `EmailLimitReached` → EX-WEB-9 body (see mapping); `409` `SlotTaken` →
    EX-WEB-8 body; `500` → `{"traceId":...}`.

**Mapping — `app/mapping/web_ui.py` (extend).**
- `to_booking_command(*, name, email, phone, note, reminder, slot, end) -> {"appointment_command":
  {...}}` (EX-WEB-3): `slot` → `start_time`, `end` → `end_time`; dedicated test cites EX-WEB-3.
- `to_booking_confirmation_view(*, appointment, timezone, business_phone) -> {"confirmation":
  {reference, dateTime, cancelNote}}` (EX-WEB-2); `dateTime` = `"%A %-d %B, %H:%M"` local.
- `to_booking_error_view(*, error, business_phone, trace_id) -> {"error": {reference, kind,
  message, returnTo, keepDetails}}` (EX-WEB-8/9): `"slot_taken"` → `kind:"slotTaken"`, `returnTo:
  "slots"`, `keepDetails:true`; `"email_limit_reached"` → `kind:"limitReached"`, `returnTo:null`.

**Web.** `web/src/lib/booking.ts` (extend): `setConfirmation({reference,dateTime,cancelNote,
email})`, `getConfirmation()`, `clearBooking()` clears it too. `web/src/lib/bff.ts` (extend):
`BffError` gains optional `kind`, `message`, `returnTo`, `keepDetails` parsed from `body.error`.
`web/src/lib/captcha.ts` (new): `getCaptchaToken() -> Promise<string>` — placeholder token until
S-012 wires Cloudflare Turnstile (R-SEC-5). `web/src/screens/ReviewBooking.tsx` (new, P3): reads
`getSlot()`/`getDetails()` (else `/`), renders the EX-WEB-3 summary + invisible-CAPTCHA slot +
Confirm; `bffPost("/booking", {…, captchaToken})`; 201 → store confirmation, `clearBooking()`, `/book/done`;
409 slotTaken → `/` with the "just booked" banner (details kept); 422 limit → EX-WEB-9 message.
`web/src/screens/BookingConfirmed.tsx` (new, P4): `getConfirmation()` (else `/`), renders EX-WEB-2
+ "A confirmation email is on its way to {email}.". `web/src/App.tsx` (2 routes): `/book/review`
→ `ReviewBooking`, `/book/done` → `BookingConfirmed`.

## Files to change
- `migrations/versions/0004_appointments_reference_sequence.py` — `CREATE SEQUENCE
  appointments_reference_seq` (reference generation, infrastructure like `sessions`/`outbox`).
- `app/repository/appointments.py` — the five functions + `Conflict` above (new).
- `app/service/booking.py` — the booking command (new).
- `app/service/slot_list.py` — `compute_slots`/`list_slots` booked-slot exclusion.
- `app/integrations/google_calendar.py` — `freebusy_recheck` (3-second timeout).
- `app/mapping/web_ui.py` — `to_booking_command`, `to_booking_confirmation_view`,
  `to_booking_error_view`.
- `app/api/web_bff.py` — `/slots` booked read + `POST /ui/api/booking`.
- `web/src/lib/booking.ts`, `web/src/lib/bff.ts`, `web/src/lib/captcha.ts`.
- `web/src/screens/ReviewBooking.tsx`, `web/src/screens/BookingConfirmed.tsx` (new).
- `web/src/App.tsx` — two routes.

Test files (none in a step): `tests/test_appointments_repository.py`, `tests/test_booking_service.py`,
`tests/test_booking_api.py` (new); `tests/test_slot_api.py`, `tests/test_web_ui_mapping.py`,
`tests/test_google_calendar.py` (extend); `web/src/screens/ReviewBooking.test.tsx`,
`web/src/screens/BookingConfirmed.test.tsx` (new).

## Size
Files: 19 (13 source + 6 test)
Diff lines: ~520

## Steps
```yaml
- id: S1
  title: References and appointment repository (INV-1 / INV-3 / booked read)
  depends_on: []
  files: [migrations/versions/0004_appointments_reference_sequence.py, app/repository/appointments.py]
  done_when: next_reference yields unique APT-0001-style strings; insert_appointment returns the
    saved row and raises Conflict on a duplicated Booked start_time; count_upcoming_booked /
    count_booked_at / load_booked_start_times behave as specified; test_appointments_repository.py
    passes against the migrated schema.
- id: S2
  title: Booking command service + booked-slot exclusion + timed free/busy re-check
  depends_on: [S1]
  files: [app/service/booking.py, app/service/slot_list.py, app/integrations/google_calendar.py]
  done_when: book() saves Booked with reminder_status, enforces INV-3 and the re-check (portal +
    freebusy→cache fallback), enqueues both outbox rows in one transaction, raises the three
    domain errors; compute_slots/list_slots drop booked starts; freebusy_recheck applies the
    3-second timeout via an injected httpx client; test_booking_service.py + freebusy-recheck
    tests pass.
- id: S3
  title: BFF booking endpoint + view-model mappings + /slots booked read
  depends_on: [S2]
  files: [app/mapping/web_ui.py, app/api/web_bff.py]
  done_when: POST /ui/api/booking returns 201 EX-WEB-2, 422 EX-WEB-6 / EX-WEB-9, 409 EX-WEB-8;
    GET /slots no longer offers a booked slot; the EX-WEB-2/3/8/9 dedicated mapping tests and
    test_booking_api.py pass (and the generic example runner skips those ids).
- id: S4
  title: Web booking state, BFF error surface and CAPTCHA token
  depends_on: [S3]
  files: [web/src/lib/booking.ts, web/src/lib/bff.ts, web/src/lib/captcha.ts]
  done_when: setConfirmation/getConfirmation hold the P4 payload; bffPost surfaces
    kind/message/returnTo/keepDetails from a booking-error body; getCaptchaToken resolves a
    placeholder token; existing lib tests still pass.
- id: S5
  title: P3 review and P4 confirmation screens + routes
  depends_on: [S4]
  files: [web/src/screens/ReviewBooking.tsx, web/src/screens/BookingConfirmed.tsx, web/src/App.tsx]
  done_when: P3 renders the EX-WEB-3 summary, sends name/email/phone/note/reminder/slot/end/
    captchaToken, and routes 201→P4, 409→P1-with-banner (details kept), 422-limit→EX-WEB-9
    message; P4 renders EX-WEB-2; ReviewBooking.test.tsx / BookingConfirmed.test.tsx pass
    [UC-001.AC2/AC5/AC7].
```

## Acceptance criteria
1. **UC-001.AC2** — a valid Confirm returns 201, saves one Booked row with a unique `APT-0001`-
   style reference, the slot disappears from `GET /slots`, EX-WEB-2 shows date/time/reference +
   the call-to-cancel note with the business phone, and a confirmation email with the `.ics`
   attachment is enqueued and (via `send_now`) logged Sent.
2. **UC-001.AC5** — two same-instant bookings for Wednesday 11:00: one commits, the other gets the
   INV-1 `Conflict` → 409 EX-WEB-8, and a refreshed `/slots` omits 11:00 while the details stay
   kept in the UI.
3. **UC-001.AC7** — 2 upcoming Booked appointments for an email → third returns 422 EX-WEB-9; one
   Cancelled or past → a new booking is allowed (limit compares case-insensitively).
4. **UC-001.AC9** — when the free/busy probe signals unavailability (3-second timeout →
   `TemporaryFailure` → `None`), the booking uses `busy_cache.get(now)` and completes without the
   3+ second wait; `freebusy_recheck` is proven to time out at 3 s with a slow mock transport.
5. **UC-001.AC13** — a slot posted for 10:00 local on 2026-03-09 (America/New_York, first day
   after "spring forward") is stored with `start_time == 2026-03-09T14:00:00Z` and the
   confirmation view/email both show `Monday 9 March, 10:00`.
6. **UC-001.AC14** — a failing confirmation-email sender leaves the appointment Booked, records
   Failed/attempts in `email_log`, and the row carries a 24-hour retry policy.

## Test plan
- UC-001.AC2 — `tests/test_booking_api.py::test_booking_saves_booked_and_sends_confirmation`
  (`@pytest.mark.req("UC-001.AC2")`): 201, one Booked row, `/slots` no longer lists it, EX-WEB-2
  body, email outbox row + email_log Sent (with a fake successful sender).
- UC-001.AC5 — `test_booking_api.py::test_two_bookings_same_slot_one_wins` (`req("UC-001.AC5")`):
  second GET/POST against the same start → 409 EX-WEB-8; a later `/slots` omits it. Web:
  `ReviewBooking.test.tsx` asserts the 409 → P1-with-banner and kept details.
- UC-001.AC7 — `test_booking_service.py` (limit rule) + `test_booking_api.py` (422 EX-WEB-9):
  2-then-refused, Cancelled/past frees the permit.
- UC-001.AC9 — `test_booking_service.py::test_confirm_falls_back_to_cached_busy` (probe → `None`,
  cached busy blocks/frees) + `test_google_calendar.py` freebusy-recheck 3-second timeout.
- UC-001.AC13 — `test_booking_api.py::test_dst_booking_stored_utc_and_shown_local`
  (`req("UC-001.AC13")`): stored `14:00Z`, shown `Monday 9 March, 10:00` in EX-WEB-2 and the email.
- UC-001.AC14 — `test_booking_service.py::test_confirmation_failure_keeps_booking_and_logs`
  (`req("UC-001.AC14")`): failed send → Booked intact + `email_log` Failed with the 24 h policy.
- EX-WEB-2/3/8/9 — `tests/test_web_ui_mapping.py` byte-for-byte dedicated tests (each
  `req("EX-WEB-n")`), which also makes `test_consumer_examples.py` skip those ids.

## Risks and assumptions
- **Reference format** is unspecified (only the `APT-0001` example exists); this plan uses a
  Postgres sequence → `APT-<zero-padded n>`, an implementation detail like `sessions`/`outbox`,
  so `persistence.yaml` (spec impact: none) is untouched. Flag if the product owner wants a
  different format.
- The Google free/busy re-check only *fires* live once S-014 supplies OAuth credentials; in S-010
  the probe returns `None` (no connected calendar) and always falls back to the cache, which is
  correct until S-014/S-015 land. AC9 is proven by the fake-timeout fallback test.
- The Google-event outbox row is enqueued `pending` but not sent in S-010 (no sender registered);
  S-011 wires the sender + sync status. Immediate `send_now` covers the email row only.
- Email matching is case-insensitive (`lower(email)`), consistent with UC-007's search.
- `keepDetails`/`returnTo` are enforced client-side (browser memory, S-009) — the backend reloads
  the slot list for the AC5 refresh.
- CAPTCHA stays a placeholder token until S-012's verification; the token is already rendered and
  sent here per `consumers/web-ui`.

Status chosen: ready.