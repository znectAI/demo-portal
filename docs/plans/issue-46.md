Status: ready

Use case: UC-001
Criteria: UC-001.AC7, UC-001.AC9, UC-001.AC13, UC-001.AC14
Pattern: P2
Spec impact: none

## Summary
Add the booking command (P2): re-check the slot is still free (INV-1 portal + Google busy), save
it as Booked with a unique `APT-` reference, enforce the 2-upcoming-per-email limit (INV-3), and
write the confirmation-email and Google-event outbox rows in the same transaction. Add
`POST /ui/api/bookings` (EX-WEB-3/2/8/9; `captchaToken` accepted and ignored), the 3-second
free/busy re-check with cache fallback (AC9), the immediate `send_now` dispatch of the email row,
and drop booked slots from the slot list. Server-side only.

## Interfaces

**BFF route** `POST /ui/api/bookings` — body `{"name": str, "email": str, "phone": str|null,
"note": str|null, "reminder": "15_min"|"1_hour"|"24_hours"|"none", "slot": "<RFC3339 UTC start>",
"captchaToken": str|null}` (token parsed, ignored; `reminder` a Pydantic `Literal`, `slot` via
the existing `_parse_utc_instant`).
- `201` → `{"confirmation": {"reference": "APT-0001", "dateTime": "Tuesday 1 December, 09:00",
  "cancelNote": "To cancel or change, please call 01234 567890"}}` (EX-WEB-2).
- `409` → `{"error": {"reference": <8 trace chars>, "kind": "slotTaken", "message": "This time
  was just booked, please pick another.", "returnTo": "slots", "keepDetails": true}}` (EX-WEB-8).
- `422` → `{"error": {"reference": <8 chars>, "kind": "limitReached", "message": "You already
  have 2 upcoming appointments. Please call 01234 567890 to book another.", "returnTo": null,
  "keepDetails": true}}` (EX-WEB-9), or EX-WEB-6 `{"fieldErrors": {…}}` for invalid name/email/note.
`GET /ui/api/slots` drops any slot that is already Booked (behaviour change only).

**Mappings** (`app/mapping/web_ui.py`, pure):
`to_booking_command(*, name, email, phone, note, reminder, slot, slot_length_minutes) -> dict`
(EX-WEB-3: `{"appointment_command": {…, end_time: slot + slot_length_minutes}}`);
`to_booking_confirmation_view(*, appointment, timezone, business_phone) -> dict` (EX-WEB-2);
`to_booking_error_view(*, error, business_phone, trace_id) -> dict` (`error` ∈
`{"slot_taken","email_limit_reached"}`, EX-WEB-8/9).

**Service** (`app/service/booking.py`):
- `BookingCommand` (frozen): `customer_name, customer_email, customer_phone (str|None), note
  (str|None), reminder_choice (ReminderChoice), start_time (aware UTC)` — no `end_time`; the
  service derives it from the stored slot length.
- `BookingResult` (frozen): `appointment: Appointment`, `email_outbox_id: int`,
  `google_outbox_id: int`.
- Errors (from a common `BookingError`): `BookingInvalidError(errors: list[tuple[str,str]])`,
  `SlotUnavailableError` (INV-2), `SlotTakenError` (INV-1/busy), `EmailLimitReachedError` (INV-3).
- `book(database_url, command, now, *, busy=()) -> BookingResult`: validate fields → INV-2
  (2 h–30 d) → INV-3 (`count_upcoming_booked`, case-insensitive) → busy overlap (duck-typed
  `.start`/`.end`) → insert Booked (`status=Booked`, `reminder_status=Pending`,
  `google_sync_status=Pending`, `flagged=False`, `reference=APT-NNNN`, `end_time` recomputed),
  translating the INV-1 index clash to `SlotTakenError`; write two rows, both
  `RetryPolicy(max_attempts=50)` (~24 h): `email` key `confirmation:{reference}` payload
  `{"type":"confirmation","appointment_reference","recipient","scheduled_time","email":
  asdict(to_confirmation_email(...))}`; `google_calendar` key `<reference>` payload
  `{"calendar_id":"primary","event": to_google_event(appointment)}`.
- `load_google_credentials(database_url, encryption_key) -> GoogleCalendarCredentials | None`
  (frozen: `calendar_id, refresh_token`): `None` when disconnected, no token, or undecryptable.

**Repository** (`app/repository/appointments.py`): `next_reference(conn)` → `"APT-0001"`
(`appointment_reference_seq`, `f"APT-{n:04d}"`); `insert_appointment(conn, appointment) -> None`
(IntegrityError on the INV-1 index → `AppointmentConflict`); `count_upcoming_booked(conn, email,
now) -> int`; `load_booked_intervals(conn, since, until) -> list[tuple[datetime, datetime]]`.

**Integration** (`app/integrations/google_calendar.py`): `recheck_freebusy(*, calendar_id,
access_token, time_min, time_max, cached, timeout_seconds=3.0) -> list[BusyInterval]` — a
`httpx.Client(timeout=timeout_seconds)` around the existing `freebusy`; fresh intervals on
success, `cached` on any timeout/error (R-INT-4, AC9).

**Config** (`app/config.py`): `google_client_id: str = ""`, `google_client_secret: SecretStr =
SecretStr("")`; `.env.example` gains the two keys.

## Files to change
- `migrations/versions/0004_appointment_reference_seq.py` — create `appointment_reference_seq`.
- `app/repository/appointments.py` — appointment rows, reference sequence, `AppointmentConflict` (new).
- `app/config.py`, `.env.example` — the two Google OAuth settings.
- `app/mapping/web_ui.py` — `to_booking_command` / `to_booking_confirmation_view` / `to_booking_error_view`.
- `app/integrations/google_calendar.py` — `recheck_freebusy`.
- `app/service/booking.py` — `book` and `load_google_credentials` (new).
- `app/service/slot_list.py` — `list_slots` merges booked intervals into the busy filter.
- `app/api/web_bff.py` — `POST /bookings` (re-check + immediate email `send_now`); `GET /slots`
  uses `list_slots` so booked slots drop out.

Test files (no step): `tests/test_repository_appointments.py`, `tests/test_booking_service.py`,
`tests/test_booking_api.py` (new); `tests/test_web_ui_mapping.py`, `tests/test_google_calendar.py`,
`tests/test_slot_api.py`, `tests/test_slot_list.py`, `tests/test_config.py` (extend).

## Size
Files: 16 (9 source + 7 test)
Diff lines: ~520

## Steps
```yaml
- id: S1
  title: Appointment repository and reference sequence
  depends_on: []
  files: [migrations/versions/0004_appointment_reference_seq.py, app/repository/appointments.py]
  done_when: next_reference returns APT-0001…; insert_appointment maps all stored columns and
    raises AppointmentConflict on a duplicate Booked start (INV-1); count_upcoming_booked
    (case-insensitive, upcoming only) and load_booked_intervals pass their repository tests.
- id: S2
  title: Booking mappings (EX-WEB-2/3/8/9)
  depends_on: []
  files: [app/mapping/web_ui.py]
  done_when: to_booking_command emits EX-WEB-3 byte-for-byte (30-min default; a dedicated test
    cites the id so the generic runner skips it); to_booking_confirmation_view /
    to_booking_error_view emit the exact EX-WEB-2/8/9 payloads (reference = first 8 trace chars).
- id: S3
  title: Free/busy re-check and Google OAuth config
  depends_on: []
  files: [app/integrations/google_calendar.py, app/config.py, .env.example]
  done_when: recheck_freebusy returns cached for a slow (>timeout) or failing freebusy and fresh
    on a quick success (AC9 unit test with a short injected client); Settings exposes the two
    Google fields defaulting empty.
- id: S4
  title: Booking command service
  depends_on: [S1]
  files: [app/service/booking.py]
  done_when: book() enforces INV-2/INV-3/INV-1 and the busy overlap, saves a Booked appointment
    with a unique reference and correct UTC bounds (AC13), writes both outbox rows with the ~24 h
    retry policy (AC14); load_google_credentials returns decrypted creds only when connected;
    service tests cover AC7, slot-taken, and the server halves of AC2/AC5.
- id: S5
  title: BFF booking route and booked-slot drop
  depends_on: [S2, S3, S4]
  files: [app/api/web_bff.py, app/service/slot_list.py]
  done_when: POST /ui/api/bookings returns 201/409/422 with the exact EX-WEB-2/8/9 bodies,
    ignores captchaToken, refreshes the token and re-checks busy when connected (AC9), falls back
    to cached busy when not connected or on failure, and dispatches the email row via send_now
    (AC14); GET /ui/api/slots no longer offers a booked slot.
```

## Acceptance criteria
1. **UC-001.AC7** — a third booking for an email with 2 upcoming Booked appointments is refused
   ("phone the business"); once one is cancelled or has ended, a new booking is allowed.
2. **UC-001.AC9** — connected: the route gets an access token and re-checks busy under a
   3-second timeout, falling back to the cached (≤5 min) busy data on a slow/failed call; not
   connected: the cache is used.
3. **UC-001.AC13** — a booking for 10:00 local the day after a clock change is stored in UTC with
   the correct offset, and its confirmation email renders 10:00 local.
4. **UC-001.AC14** — a failing confirmation email is retried (24 h policy) and each failure is
   recorded in `email_log`, without affecting the saved booking.
   (Server halves of UC-001.AC2/AC5 — Booked, slot dropped, one winner — are proven here; S-026
   delivers those two end to end.)

## Test plan
- UC-001.AC7 — `test_booking_service.py` (`req("UC-001.AC7")`): 2 upcoming → third `book` raises
  `EmailLimitReachedError`; Cancelled/past frees a slot; `test_booking_api.py`: `POST` → 422 with
  the EX-WEB-9 body.
- UC-001.AC9 — `test_google_calendar.py` (`req("UC-001.AC9")`): slow `MockTransport` → `cached`,
  fast → fresh. `test_booking_api.py` (`req("UC-001.AC9")`): seeded connected `google_connection`
  + monkeypatched token/freebusy → busy slot 409, re-check failure proceeds on cache, "not
  connected" never calls Google.
- UC-001.AC13 — `test_booking_service.py` (`req("UC-001.AC13")`): seed `America/New_York`, book
  the UTC instant for 10:00 on Monday 2026-11-02 (after the fall-back); assert stored 15:00Z
  (UTC-5) unchanged and `to_confirmation_email` shows "10:00".
- UC-001.AC14 — `test_booking_service.py` (`req("UC-001.AC14")`): `book` writes the
  `confirmation` row (`max_attempts=50`, base 60/cap 1800). `test_booking_api.py`
  (`req("UC-001.AC14")`): `POST` with a failing email sender under the `email` channel →
  `send_now` invokes it, `email_log` records `Failed` with increasing `attempts`, appointment
  stays Booked.
- EX-WEB-2/3/8/9 — `test_web_ui_mapping.py` dedicated tests (each `req("EX-WEB-n")`).
- Booked-slot drop (server half of AC2/AC5) — `test_slot_api.py` / `test_slot_list.py`: after a
  booking the slot leaves `GET /ui/api/slots`; two `book` calls → one Booked + one
  `SlotTakenError` (INV-1 index).
- `test_config.py` — the two Google settings exist and default empty.

## Risks and assumptions
- `APT-NNNN` uses a Postgres sequence (new migration). `nextval` is non-transactional, so a
  rolled-back booking still consumes a number and references may gap — uniqueness is what matters.
- Getting the access token per booking adds an OAuth round-trip plus the freebusy call; both fall
  back to the cache on failure, and the 3-second timeout applies to the freebusy call. The p95 2 s
  figure is S-020's load test; S-015 later caches the short-lived token.
- The `google_calendar` outbox row stays `pending` until S-011 registers its sender; `primary` is
  the CR-2 calendar decision.
- `send_now` is synchronous in the route and the email sender uses httpx's default timeout, so a
  slow email service could add Confirm latency; NFR-2's target is verified in S-020.
- INV-3 is enforced by a same-transaction count (no DB constraint is specified, unlike INV-1's
  index), and email matching is case-insensitive per UC-007; a concurrent limit race is out of
  scope.

Status chosen: ready.