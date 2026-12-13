Status: ready

Use case: UC-004
Criteria: UC-004.AC2
Pattern: P3
Spec impact: none

## Summary

Detect a revoked/expired Google OAuth grant at the next token refresh (the call the portal
makes before any Google request), flip `google_connection.connection_status` to `revoked`, and
enqueue the owner's one alert email. The row that detected the revocation is then treated as a
normal retryable failure — it keeps retrying on the existing 1→30-minute schedule and fails
after 24 hours like every other Google row (R-INT-7); it is *not* parked. When the owner
reconnects through the S-014 flow, every still-`pending` `google_calendar` outbox row is reset
so the S-011 sync handler creates its event on the next drain.

## Interfaces

**Integrations**

- `senders.GrantRevoked(IntegrationError)` — new exception: the OAuth refresh token was
  rejected by Google as invalid (revoked or expired). Not a `TemporaryFailure`/`PermanentFailure`;
  the dispatcher handles it specially (mark revoked, then retry normally).
- `refresh_access_token(*, refresh_token, client_id, client_secret, client=None) -> TokenSet`
  now raises `senders.GrantRevoked` when the token endpoint answers HTTP 400 with a JSON body
  whose `error == "invalid_grant"`. Other 4xx stay `PermanentFailure`; 429/5xx/timeout stay
  `TemporaryFailure`. Implemented by refactoring the internal token POST so the refresh path can
  read the 400 body before the standard 4xx mapping.
- `exchange_code(...)` unchanged: a 400 `invalid_grant` (a stale connect link) still raises
  `PermanentFailure`, never `GrantRevoked`.

**Repository**

- `google_connection.set_status_if_connected(conn, *, status: GoogleConnectionStatus) -> bool` —
  `UPDATE google_connection SET connection_status = :status WHERE connection_status = 'connected'`
  in the caller's transaction; returns `True` iff a row transitioned (once-per-episode guard).
- `outbox.re_enqueue_pending(database_url, channel: str, now: datetime) -> int` — set
  `next_attempt_at = now`, `attempts = 0`, `last_error = NULL` for every `pending` row on
  `channel`; return the count.

**Mapping**

- `to_google_reconnect_alert_email(*, owner_email: str, trace_id: str) -> AlertEmail` — subject
  "Reconnect your Google Calendar"; text/HTML bodies name the revoked connection and the trace id.

**Service (new `app/service/google_connection.py`)**

- `mark_revoked(database_url: str, *, now: datetime, trace_id: str) -> bool` — in one transaction:
  `set_status_if_connected(conn, status=REVOKED)`; if it transitions, enqueue one `email`-channel
  outbox row (`type="alert"`, `recipient=owner_notification_email`, `scheduled_time`,
  `email=asdict(to_google_reconnect_alert_email(...))`, key `alert:google-connection:{trace_id}`,
  retry policy `max_attempts=4`). Returns `True` on a transition (also when there is no
  notification email — the status is still marked revoked), `False` when already revoked/expired
  or never connected.
- `re_enqueue_pending_google_events(database_url: str, now: datetime) -> int` — wraps
  `outbox.re_enqueue_pending(database_url, channel="google_calendar", now)`.

**Sync handler (`CalendarSyncHandler`)**

- `on_revoked(self, row: OutboxRow, now: datetime) -> None` —
  `mark_revoked(self._database_url, now=now, trace_id=row.trace_id)`. Idempotent across the
  row's retries (the status transition guards the alert).

**Jobs**

- `jobs.outbox.SyncHandler` protocol gains `on_revoked(self, row, now) -> None`.
- `_dispatch`: add an `except senders.GrantRevoked` clause before the generic handler — call
  `sync.on_revoked(row, now)` (when a handler is registered) then `_retry_or_fail(...)`, exactly
  the normal retryable path. No `_PARK_FOR`, no special `pending` parking; the row retries and
  after `max_attempts` fails like the others.

**Connect flow**

- `connect_google_calendar(database_url, encryption_key, *, refresh_token, calendar_id="primary",
  now=None) -> GoogleConnection` — after the upsert to `connected`, calls
  `re_enqueue_pending_google_events(database_url, now or datetime.now(UTC))`.

**Polls (S-015, S-016)**

- `jobs.busy_time.make_busy_reader_factory` and `jobs.event_status.make_reader_factory`: wrap the
  `refresh_access_token(...)` call; on `senders.GrantRevoked`, call
  `mark_revoked(database_url=database_url, now=datetime.now(UTC), trace_id=current_trace_id())`
  and return the already-existing "unavailable" reader (`lambda ...: None` /
  `lambda event_id: EventUnavailable()`). Other token failures keep their current behaviour.

## Files to change

Source (each in exactly one step): `app/integrations/senders.py`,
`app/integrations/google_calendar.py`, `app/repository/google_connection.py`,
`app/repository/outbox.py`, `app/mapping/email_service.py`,
`app/service/google_connection.py` (new), `app/service/calendar_sync.py`,
`app/service/google_connect.py`, `app/jobs/outbox.py`, `app/jobs/busy_time.py`,
`app/jobs/event_status.py`.

Tests (belong to no step): `tests/test_google_reconnection.py` (new — the UC-004.AC2 test and the
`mark_revoked`/`re_enqueue_pending_google_events` service tests), plus edits to
`test_google_calendar.py`, `test_google_connection_repository.py`, `test_outbox_repository.py`,
`test_outbox_sync_hooks.py`, `test_calendar_sync.py`, `test_busy_time_job.py`,
`test_event_status_job.py`, `test_email_mapping.py`, `test_google_connect_service.py`.

## Size

Files: 21 (11 source, 10 test files added/edited)
Diff lines: ~400 added/changed (tests included)

## Steps

```yaml
- id: S1
  title: Revocation signal and repository primitives
  depends_on: []
  files: [app/integrations/senders.py, app/integrations/google_calendar.py,
          app/repository/google_connection.py, app/repository/outbox.py]
  done_when: >
    A fake httpx token endpoint returning 400 {"error": "invalid_grant"} makes the real
    refresh_access_token raise senders.GrantRevoked (other 400s still PermanentFailure, and
    exchange_code on the same 400 body still raises PermanentFailure); set_status_if_connected
    reports True exactly on a connected→revoked transition; re_enqueue_pending resets only the
    pending rows of the given channel.
- id: S2
  title: Reconnect alert mapping and the revocation service
  depends_on: [S1]
  files: [app/mapping/email_service.py, app/service/google_connection.py]
  done_when: >
    mark_revoked on a connected row sets connection_status=revoked and enqueues exactly one
    email-channel alert row keyed alert:google-connection:{trace_id}; a second call is a no-op
    (False, no row); when there is no notification email the status still flips to revoked;
    re_enqueue_pending_google_events resets pending google_calendar rows.
- id: S3
  title: Dispatch revocation handling and reconnect re-enqueue
  depends_on: [S2]
  files: [app/jobs/outbox.py, app/service/calendar_sync.py, app/service/google_connect.py]
  done_when: >
    Dispatching a google_calendar row whose sender raises GrantRevoked calls on_revoked
    (connection revoked + one alert) and then follows the normal retry path — the row stays
    pending with attempt/backoff advanced, and eventually fails after max_attempts like any
    other row (never parked); connect_google_calendar re-enqueues pending google_calendar rows
    so a later drain creates the events.
- id: S4
  title: Poll detection of a revoked grant
  depends_on: [S2]
  files: [app/jobs/busy_time.py, app/jobs/event_status.py]
  done_when: >
    A busy_time or event_status run whose token refresh raises GrantRevoked marks the
    connection revoked (alert enqueued once) and yields the unavailable reader instead of
    raising out of the run.
```

## Acceptance criteria

1. **UC-004.AC2** — Given the owner's Google authorisation is revoked, when the portal next
   calls Google, the owner receives an alert email and the settings page shows a "reconnect
   Google Calendar" banner; after reconnecting, pending events are created.

## Test plan

- `@pytest.mark.req("UC-004.AC2")` — `tests/test_google_reconnection.py`: seed a `connected`
  connection, settings with an owner notification email, one Booked appointment and its pending
  `google_calendar` outbox row. Then drive the dispatcher (`jobs.run`) with the **real**
  `GoogleCalendarEventSender` wired to a token callable that calls the real
  `refresh_access_token` against an `httpx.MockTransport` token endpoint returning HTTP 400
  `{"error": "invalid_grant"}` — no fake `GrantRevoked`-raising sender. Assert the row is still
  `pending` (not `failed`), `connection_status` is `revoked`, one `email`-channel alert row
  exists, and `to_settings_view` renders `banner.kind == "reconnectGoogle"`. Then reconnect via
  `connect_google_calendar` and drain again with a succeeding token/event endpoint: assert
  `google_sync_status == Synced` with a `google_event_id` (pending events created).
- `refresh_access_token` → `GrantRevoked` on 400 `invalid_grant`; other 4xx → `PermanentFailure`;
  **`exchange_code` on 400 `invalid_grant` → `PermanentFailure`** (stale connect link never
  raises `GrantRevoked`): `test_google_calendar.py`.
- `set_status_if_connected` transition guard; `re_enqueue_pending` channel/status filter:
  `test_google_connection_repository.py` / `test_outbox_repository.py`.
- `mark_revoked` exactly-once, no-email-still-marks-revoked; `re_enqueue_pending_google_events`:
  `test_google_reconnection.py`.
- Dispatcher handles `GrantRevoked` by `on_revoked` + normal retry (no parking, no `on_failed`
  on first attempt), and the `SyncHandler` protocol exposes `on_revoked`:
  `test_outbox_sync_hooks.py`.
- `CalendarSyncHandler.on_revoked` marks revoked + enqueues one alert: `test_calendar_sync.py`.
- Poll detection (busy-time, event-status) marks revoked + yields the unavailable reader:
  `test_busy_time_job.py`, `test_event_status_job.py`.
- `to_google_reconnect_alert_email` body/subject: `test_email_mapping.py`.
- Reconnect re-enqueues pending google rows: `test_google_connect_service.py` (extended).

## Risks and assumptions

- **`invalid_grant` maps to `revoked` only.** Google reports an expired refresh token under the
  same `invalid_grant`, so this story never writes `expired`; the banner/alert treat both alike.
  Distinguishing them would be separate detection.
- **No parking.** Per the decision, `GrantRevoked` uses the ordinary retry path, so the detecting
  row keeps retrying and fails after 24 hours; no `_PARK_FOR` survives. `mark_revoked` runs once
  (transition guard), so the reconnect alert fires once even though the row retries.
- **Reconnect resets pending rows, not failed rows.** Rows that exhausted their 24 h window
  before a reconnect stay `failed` (their appointments `Failed`), matching S-011.
- **Detection also comes from the polls.** The busy-time/event-status token refresh is equally a
  detection point; on `GrantRevoked` it marks revoked and degrades to the unavailable reader,
  never crashing the run.
- **No spec change.** The behaviour, the `connection_status` enum and the `alert` email type
  already exist in UC-004, `consumers/google-calendar.md`, canonical.yaml and persistence.yaml.

I chose **Status: ready**.