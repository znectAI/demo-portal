Status: ready

Use case: none
Criteria: none
Pattern: P1, P3
Spec impact: none

## Summary
Add the Google Calendar client (`integrations/google_calendar.py`, httpx) and the event mapping
(`mapping/google_calendar.py`): the `to_google_event` mapping EX-GCAL-1 (with the `portalRef`
extended property), the freebusy query for busy intervals (P1), the OAuth token-exchange helpers,
and an outbox event-creation sender (P3, channel `google_calendar`) whose idempotency key is the
appointment reference and whose de-dup is the `portalRef` list-then-create. Wiring (registering
the sender, reading the encrypted refresh token) is deferred to S-014/S-010, which own the
connection state; S-006 builds the mechanism those stories consume.

## Interfaces

Mapping — `app/mapping/google_calendar.py` (imports `app.canonical` + stdlib only):

- `to_google_event(appointment: Appointment) -> dict[str, Any]` — EX-GCAL-1. Returns
  `{"summary": "Appointment: <customer_name>", "start": {"dateTime": <UTC ISO-8601 Z>},
  "end": {"dateTime": <UTC ISO-8601 Z>}, "description": <\n-joined lines>,
  "extendedProperties": {"private": {"portalRef": <reference>}}}`. `dateTime` is
  `start_time`/`end_time` in UTC formatted `%Y-%m-%dT%H:%M:%SZ` (exact `…T09:00:00Z`).
  Description lines, in order, one per line: `Reference: <ref>`, `Email: <email>`,
  `Phone: <phone>` (only when `customer_phone` is non-empty), `Note: <note>` (only when
  `note` is non-empty), and `Reminder: <wording>` where the wording is `15_min`→
  "15 minutes before", `1_hour`→"1 hour before", `24_hours`→"24 hours before",
  `none`→"No reminder" (R-RULE-6).

Client — `app/integrations/google_calendar.py` (httpx; imports `app.canonical` and
`app.integrations.senders` only):

- Constants: `GOOGLE_CALENDAR_CHANNEL = "google_calendar"`,
  `GOOGLE_CALENDAR_BASE_URL = "https://www.googleapis.com/calendar/v3"`,
  `GOOGLE_OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"`,
  `GOOGLE_CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.events",
  "https://www.googleapis.com/auth/calendar.freebusy"]` (R-INT-5).
- `@dataclass(frozen=True) class TokenSet`: `access_token: str`, `refresh_token: str | None =
  None`, `expires_in: int = 3600`, `token_type: str = "Bearer"`.
- `exchange_code(*, code: str, redirect_uri: str, client_id: str, client_secret: str,
  client: httpx.Client | None = None) -> TokenSet` — POST token URL, form
  `grant_type=authorization_code` + `code`/`redirect_uri`/`client_id`/`client_secret`; 2xx → the
  returned JSON (`access_token`, `refresh_token`, `expires_in`, `token_type`).
- `refresh_access_token(*, refresh_token: str, client_id: str, client_secret: str,
  client: httpx.Client | None = None) -> TokenSet` — same endpoint, `grant_type=refresh_token`;
  no new `refresh_token`.
- Both token helpers: 4xx → `senders.PermanentFailure`; timeout/5xx/connection →
  `senders.TemporaryFailure` (reuses the sent error types).
- `@dataclass(frozen=True) class BusyInterval`: `start: datetime`, `end: datetime` (both UTC).
- `freebusy(*, calendar_id: str, access_token: str, time_min: datetime, time_max: datetime,
  client: httpx.Client | None = None) -> list[BusyInterval]` — POST `{BASE}/freeBusy` with
  `Authorization: Bearer <access_token>` and body `{"timeMin": iso, "timeMax": iso,
  "items": [{"id": calendar_id}]}`; 2xx → parse `calendars[calendar_id].busy[]` into
  `BusyInterval`s (missing calendar/busy → `[]`); 4xx → `PermanentFailure`, timeout/5xx →
  `TemporaryFailure`. The 3-second Confirm timeout is the caller's `httpx.Client(timeout=3.0)`
  (R-INT-4), not hardcoded here.
- `class GoogleCalendarEventSender` (implements `Sender`):
  `__init__(self, *, get_access_token: Callable[[], str], client: httpx.Client | None = None)`.
  - `send(self, *, payload: Mapping[str, Any], idempotency_key: str, trace_id: str) -> None`.
    Payload envelope = `{"calendar_id": str, "event": <to_google_event output>}`; the outbox
    `idempotency_key` is the appointment reference (== `portalRef`). Steps: (1) GET
    `{BASE}/calendars/{calendar_id}/events?privateExtendedProperty=portalRef%3D{ref}` under
    the Bearer token — if any item exists, return `None` (already created, idempotent, R-AC-8);
    (2) else POST `{BASE}/calendars/{calendar_id}/events` with the Bearer token and the event as
    the JSON body. 2xx → `None`; 4xx → `PermanentFailure`; timeout/5xx/connection →
    `TemporaryFailure`; payload missing `calendar_id`/`event` → `PermanentFailure` before any
    HTTP call. No database write here: `google_sync_status`/`google_event_id` are S-011's job.

## Files to change
- `app/mapping/google_calendar.py` — `to_google_event` (EX-GCAL-1) with the description-line
  and reminder-wording rules above.
- `app/integrations/google_calendar.py` — the constants, `TokenSet`, `exchange_code`,
  `refresh_access_token`, `BusyInterval`, `freebusy`, `GoogleCalendarEventSender`.
- `tests/test_google_calendar_mapping.py` — dedicated EX-GCAL-1 tests (cites `EX-GCAL-1`, so the
  generic runner skips it).
- `tests/test_google_calendar.py` — OAuth helpers, `freebusy`, and the sender, via
  `httpx.MockTransport`.

## Size
Files: 4
Diff lines: ~380

## Steps
```yaml
- id: S1
  title: Google event mapping (EX-GCAL-1)
  depends_on: []
  files: [app/mapping/google_calendar.py]
  done_when: to_google_event returns the exact summary/start/end/description/extendedProperties
    for the EX-GCAL-1 input (byte-for-byte), omits Phone/Note when empty, and renders all four
    reminder wordings (R-RULE-6).
- id: S2
  title: Google Calendar client (OAuth, freebusy, event sender)
  depends_on: []
  files: [app/integrations/google_calendar.py]
  done_when: exchange_code/refresh_access_token POST the token endpoint and yield a TokenSet;
    freebusy POSTs /freeBusy and yields BusyIntervals; GoogleCalendarEventSender lists by portalRef
    then creates once, mapping 2xx/4xx/timeout to the Sender contract — all through an injected
    httpx.MockTransport.
```

## Acceptance criteria
1. **EX-GCAL-1** — `to_google_event` produces the documented event body (title, start/end,
   description, `extendedProperties.private.portalRef`) and matches the spec example exactly.
2. **R-RULE-6** — the description's `Reminder:` line uses "15 minutes before" / "1 hour before" /
   "24 hours before" / "No reminder" for each `reminder_choice`; empty phone/note omit their lines.
3. **R-INT-4 / R-AC-8 (P3)** — the sender creates exactly one event across retries: it lists by
   `portalRef` first (idempotency key = appointment reference), skips when one exists, and maps
   2xx → `None`, 4xx → `PermanentFailure`, timeout/5xx → `TemporaryFailure`.
4. **R-INT-3 (P1)** — `freebusy` POSTs the freeBusy query for one calendar and returns the parsed
   busy intervals.
5. **R-INT-5** — `exchange_code`/`refresh_access_token` perform the OAuth token exchanges against
   the Google token endpoint and return `TokenSet`.
6. **Tooling** — `ruff`, `ruff format --check`, `lint-imports`, `spec_check`, `pytest` pass; only
   `app.integrations` imports httpx.

## Test plan
- AC1/AC2 — `test_google_calendar_mapping.py::test_ex_gcal_1_matches_spec_example` (`EX-GCAL-1`),
  plus `test_description_reminder_wordings` and `test_description_omits_empty_phone_note`
  (`R-RULE-6`).
- AC3 — `test_google_calendar.py::{test_send_lists_by_portalref_then_creates,
  test_send_skips_when_event_exists, test_retryable_failure_on_5xx, test_permanent_failure_on_4xx,
  test_missing_envelope_permanent_failure}` (`P3` / `R-AC-8`), via `httpx.MockTransport`.
- AC4 — `test_google_calendar.py::test_freebusy_returns_busy_intervals` and
  `test_freebusy_empty_calendar` (`R-INT-3`).
- AC5 — `test_google_calendar.py::test_exchange_code_form_and_tokenset` and
  `test_refresh_access_token` (`R-INT-5`).
- AC6 — exercised by CI (`ruff`, `lint-imports`, `spec_check`, `pytest -q`).

## Risks and assumptions
- **Deferred wiring**: the sender is not registered in `app/main.py` here. Reading the encrypted
  refresh token needs the google-connection repository/service built by S-014 (connect) and S-010
  (enqueue), so S-014/S-010 construct `GoogleCalendarEventSender` with a `get_access_token`
  callable (refresh-from-DB) and `register_sender(GOOGLE_CALENDAR_CHANNEL, ...)`. Until then the
  channel has no sender and an enqueued row would `mark_failed` — acceptable since nothing enqueues
  Google rows yet.
- **Idempotency by `portalRef`**: Google Calendar v3 has no `Idempotency-Key` header (unlike the
  email service), so R-AC-8 is met by listing events with `privateExtendedProperty=portalRef=…`
  before creating. Two events *can* share a `portalRef` if created out-of-band; the list-then-create
  is the documented guard, and the poll (S-016) reads by the same key.
- **Reminder wording** comes straight from R-RULE-6 ("15 minutes before", "1 hour before",
  "24 hours before", "no reminder" → "No reminder"), matching `screens.md`; not a new business rule.
- **No Google config in this story**: the OAuth client id/secret are function parameters to the
  helpers; S-014 adds them to `Settings`/`.env.example` (X5). The `freebusy` 3-second Confirm
  timeout (R-INT-4) is supplied by the caller's injected client, so the 5-minute poll reuses it.
- **No spec change**: `EX-GCAL-1` already exists and the two new modules sit inside the existing
  `app.mapping`/`app.integrations` layers, so `specs/` and `.importlinter` are untouched.

Status chosen: ready.