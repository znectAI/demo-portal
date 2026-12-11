Status: ready

Use case: UC-001
Criteria: UC-001.AC3, UC-001.AC8
Pattern: P3
Spec impact: none

## Summary
Build the Google event sync handler behind the `google_calendar` outbox channel (S-004's
dispatcher + S-006's client). On a successful send it stores the event id and sets
`google_sync_status=Synced`; on retryable failure it leaves the appointment `Pending` (the
outbox backoff already retries at 1, 2, 4 … min capped at 30, up to ~24 h) and raises the
owner's 1-hour and final-failure alert emails; exactly one event is created because the
idempotency key is the appointment reference (portalRef list-then-create, S-006).

## Interfaces

`app/integrations/senders.py`
- `Sender.send(self, *, payload, idempotency_key, trace_id) -> Any` (was `-> None`): "return
  the partner reference on success (e.g. the created event id), else `None` for senders with
  nothing to record; raise `TemporaryFailure`/`PermanentFailure` on failure." `EmailServiceSender`
  still returns `None`.

`app/integrations/google_calendar.py`
- `GoogleCalendarEventSender.send(...,) -> str`: returns the Google event id — `items[0]["id"]`
  from the `portalRef` list when the event already exists (idempotent, R-AC-8), else
  `create_response.json()["id"]` from the create call. Failure/missing-envelope behaviour unchanged.

`app/repository/outbox.py`
- `has_idempotency_key(database_url: str, idempotency_key: str) -> bool` — `True` when any outbox
  row (any status) carries that key; used to make each alert fire exactly once.

`app/repository/appointments.py`
- `mark_google_synced(conn, reference: str, event_id: str) -> None` — set `google_event_id=event_id`,
  `google_sync_status='Synced'` for the row by `reference`.
- `mark_google_failed(conn, reference: str) -> None` — set `google_sync_status='Failed'` for the row
  by `reference` (leaves `google_event_id` unchanged — still NULL).

`app/mapping/email_service.py`
- `@dataclass(frozen=True) AlertEmail`: `to`, `subject`, `text_body`, `html_body`.
- `to_google_sync_alert_email(*, owner_email: str, stage: Literal["hour", "final"], reference: str,
  trace_id: str) -> AlertEmail`. `hour`: subject "Google Calendar sync is delayed", body names the
  reference and trace id and says the event hasn't reached the calendar after over an hour of
  failures. `final`: subject "Google Calendar sync failed", body says the event could not be created,
  its sync status is now Failed, and names the reference and trace id (X1 alerts name the trace ids).

`app/jobs/outbox.py`
- `register_sync(channel: str, handler: SyncHandler) -> None` — sibling of `register_sender`.
- `SyncHandler` protocol (defined here; values are duck-typed, service does not import jobs):
  `on_sent(row: OutboxRow, result: Any) -> None`,
  `on_retry(row: OutboxRow, now: datetime) -> None`,
  `on_failed(row: OutboxRow) -> None`.
- `_dispatch` invokes `on_sent` after `mark_sent`; `on_retry` after a reschedule (TemporaryFailure
  / unexpected error that stays pending); `on_failed` after `mark_failed` (PermanentFailure or
  exhaustion). Trace is already restored to `row.trace_id` before these run.

`app/service/calendar_sync.py` (new)
- `class CalendarSyncHandler: __init__(database_url: str)`.
  - `on_sent(row, result)` → `mark_google_synced(reference=row.idempotency_key, event_id=str(result))`.
  - `on_retry(row, now)` → when `now - row.created_at >= timedelta(hours=1)` and no `hour` alert
    exists, enqueue it.
  - `on_failed(row)` → `mark_google_failed(reference=row.idempotency_key)`, then enqueue the `final` alert.
  - `_enqueue_alert(*, reference, stage, trace_id, now) -> int | None` reads
    `settings.owner_notification_email`, inserts an `email`-channel outbox row keyed
    `alert:google-sync:{stage}:{reference}` (retry `RetryPolicy(max_attempts=4)`), payload
    `{"type": "alert", "appointment_reference": reference, "recipient": owner_email,
    "scheduled_time": <ISO-8601 UTC now>, "email": asdict(to_google_sync_alert_email(...))}`; returns
    the new id, or `None` when `has_idempotency_key` already holds that key.

`app/main.py`
- Register both under the Google channel: `GoogleCalendarEventSender(get_access_token=…)` where the
  callable loads the decrypted refresh token (`load_google_credentials`) and calls
  `refresh_access_token`; a `None` connection raises `senders.TemporaryFailure("Google Calendar is
  not connected")`. Also `register_sync(GOOGLE_CALENDAR_CHANNEL, CalendarSyncHandler(database_url=…))`.

## Files to change
- `app/integrations/senders.py` — widen `Sender.send` return to `Any`.
- `app/integrations/google_calendar.py` — sender returns the created/existing event id.
- `app/repository/outbox.py` — add `has_idempotency_key`.
- `app/repository/appointments.py` — add `mark_google_synced` / `mark_google_failed`.
- `app/mapping/email_service.py` — add `AlertEmail` + `to_google_sync_alert_email`.
- `app/jobs/outbox.py` — sync-handler registry and `_dispatch` hooks.
- `app/service/calendar_sync.py` — new `CalendarSyncHandler`.
- `app/main.py` — register the Google sender and sync handler.
- `tests/test_calendar_sync.py` (new), `tests/test_google_calendar.py` (extend),
  `tests/test_email_mapping.py` (extend).

## Size
Files: 11 (8 source + 3 test)
Diff lines: ~430

## Steps
```yaml
- id: S1
  title: Sender returns the Google event id
  depends_on: []
  files: [app/integrations/senders.py, app/integrations/google_calendar.py]
  done_when: GoogleCalendarEventSender.send returns items[0]["id"] when portalRef already exists
    and created.json()["id"] after the create, via httpx.MockTransport; EmailServiceSender still
    returns None (type-checked protocol widened to Any).
- id: S2
  title: Appointment sync-status and outbox-key repository additions
  depends_on: []
  files: [app/repository/appointments.py, app/repository/outbox.py]
  done_when: mark_google_synced sets google_event_id + Synced by reference; mark_google_failed
    sets Failed; has_idempotency_key reflects an inserted row (all against migrated Postgres).
- id: S3
  title: Google sync alert email mapping
  depends_on: []
  files: [app/mapping/email_service.py]
  done_when: to_google_sync_alert_email returns the exact subject/text/html for stage "hour" and
    "final", naming the reference and trace id, addressed to the owner email.
- id: S4
  title: Dispatcher sync hooks
  depends_on: []
  files: [app/jobs/outbox.py]
  done_when: register_sync wires a handler per channel; _dispatch calls on_sent after mark_sent,
    on_retry after a reschedule, on_failed after mark_failed — asserted with a fake handler that
    records the calls and sees the restored row trace id.
- id: S5
  title: Calendar sync handler
  depends_on: [S2, S3, S4]
  files: [app/service/calendar_sync.py]
  done_when: with a registered sync handler, run(now) sets Synced + event id on success; keeps
    Pending through retries; enqueues exactly one "hour" alert after 1 h and one "final" alert on
    exhaustion with the appointment set Failed; a recovery path ends Synced with a single event id.
- id: S6
  title: Wire the Google sender and sync handler
  depends_on: [S1, S5]
  files: [app/main.py]
  done_when: create_app registers GoogleCalendarEventSender and CalendarSyncHandler under
    "google_calendar"; a booking flow drives run(now) to create the event and set the appointment
    Synced, and a not-connected Google channel leaves the row Pending (retryable).
```

## Acceptance criteria
1. **UC-001.AC3** — after the Google event outbox row is dispatched successfully, the appointment's
   `google_event_id` stores the event id and `google_sync_status` is `Synced`; the event body still
   matches `EX-GCAL-1` / `to_google_event` (S-006).
2. **UC-001.AC8** — when Google keeps returning retryable errors: the booking stays confirmed, the
   appointment's `google_sync_status` stays `Pending`, retries follow the 1→30-minute capped,
   ~24-hour schedule, the owner gets an alert email after 1 hour of failures (once) and a second
   alert at final failure when `google_sync_status` becomes `Failed`; when Google recovers, exactly
   one event is created (stable reference idempotency key) and the appointment ends `Synced`.

## Test plan
- **UC-001.AC3** — `tests/test_calendar_sync.py::test_success_sets_synced_and_event_id`
  (`@pytest.mark.req("UC-001.AC3")`): a scripted sender returns an event id; `run(now)` → appointment
  `google_event_id` set, `google_sync_status == Synced`, outbox row sent.
- **UC-001.AC8 (retry + Pending)** — `test_calendar_sync.py::test_pending_through_retries` and
  `test_backoff_caps_at_thirty_minutes` (`req("UC-001.AC8")`): scripted `TemporaryFailure`; driving
  `run` at increasing `now` keeps the appointment `Pending` and the row pending with 1,2,4…,30,30
  minute `next_attempt_at`s.
- **UC-001.AC8 (1-hour alert, once)** — `test_calendar_sync.py::test_alert_after_one_hour_once`
  (`req("UC-001.AC8")`): no `alert` row before 1 h; after 1 h exactly one `email` row keyed
  `alert:google-sync:hour:…` addressed to `owner_notification_email`; further retries add none.
- **UC-001.AC8 (final failure + second alert)** — `test_calendar_sync.py::test_final_failure_sets_failed_and_second_alert`
  (`req("UC-001.AC8")`): exhaust the row (small `max_attempts` in the fixture) → appointment
  `google_sync_status == Failed`, outbox row `failed`, a distinct `final` alert email enqueued.
- **UC-001.AC8 (no duplicates)** — `test_calendar_sync.py::test_recovery_creates_no_duplicate`
  (`req("UC-001.AC8")`): scripted `[TemporaryFailure, event-id]`; both attempts receive the same
  idempotency key (reference); appointment ends `Synced` with one event id and one sent row.
- Sender return value — `tests/test_google_calendar.py::{test_send_returns_created_event_id,
  test_send_returns_existing_event_id}` (extend; `req("P3")`).
- Alert mapping — `tests/test_email_mapping.py::{test_google_sync_alert_email_hour,
  test_google_sync_alert_email_final}` (extend; plain unit tests).

## Risks and assumptions
- **No spec change**: `UC-001.AC3`/`AC8` and `consumers/google-calendar.md` already specify this
  behaviour, so `specs/` and `.importlinter` are untouched.
- **First attempt is via the retry job, not the route**: S-010 left the Google row out of the
  route's immediate `send_now`; I keep it that way to avoid adding two synchronous Google calls to
  Confirm (NFR-2). The row is due immediately, so the next ≤1-minute outbox drain delivers it well
  inside AC3's 5-minute window (NFR-4, S-004).
- **Alerts fire on their own outbox drain**: the alert email is enqueued (not synchronously sent)
  and goes out on the next outbox tick — the ≤1-minute cadence keeps "after 1 hour"/"at final
  failure" honest. Trace id on the alert row is captured from the restored booking trace (X1).
- **Revocation (401) is terminal here**: `_call` maps 401→`PermanentFailure`, so a revoked grant
  fails the row immediately (no 1-hour alert, one final alert). The reconnect/re-enqueue story
  (S-025) owns recovering that; the final-alert wording is kept generic so it fits both the ~24 h
  exhaustion and an immediate permanent failure.
- **Sync status and outbox row update are separate transactions** (P-ADR-004): a crash between
  `mark_sent` and `mark_google_synced` would leave a sent row and a pending status; the next
  dispatch is idempotent (portalRef list-then-create), so it converges without a duplicate.
- **Alert de-dup by outbox key**: exactly-once alerting relies on `has_idempotency_key`; a prior
  alert for the same `(stage, reference)` is never enqueued twice.

Status chosen: ready.