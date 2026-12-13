Status: ready

Use case: UC-004
Criteria: UC-004.AC2
Pattern: P3
Spec impact: none

## Summary

Detect a revoked/expired Google OAuth grant at the next token refresh (the call the portal
makes before any Google request), flip `google_connection.connection_status` to `revoked`,
enqueue the owner's one alert email, and let the existing S-024 banner render. When the owner
reconnects through the S-014 flow, re-enqueue the still-pending `google_calendar` outbox rows so
the S-011 sync handler creates their events. The detection runs in the outbox dispatch and in
the S-015/S-016 polls, whichever reclaims the token first.

## Interfaces

**Integrations**

- `senders.GrantRevoked(IntegrationError)` — new terminal-outcome exception: the partner
  rejected the credentials as no longer valid; the row must be parked, not retried/failed.
- `refresh_access_token(*, refresh_token, client_id, client_secret, client=None) -> TokenSet`
  now raises `senders.GrantRevoked` when the token endpoint answers HTTP 400 with a JSON body
  whose `error == "invalid_grant"` (Google's signal for a revoked or expired refresh token).
  Other 4xx stay `PermanentFailure`; 429/5xx/timeout stay `TemporaryFailure`. `exchange_code`
  is unchanged.

**Repository**

- `google_connection.set_status_if_connected(conn, status: GoogleConnectionStatus) -> bool` —
  `UPDATE google_connection SET connection_status = :status WHERE connection_status =
  'connected'` in the caller's transaction; returns `True` iff a row actually transitioned
  (atomic once-per-episode guard).
- `outbox.re_enqueue_pending(database_url, channel: str, now: datetime) -> int` — set
  `next_attempt_at = now, attempts = 0` for every `pending` row on `channel`; return the count.

**Mapping**

- `to_google_reconnect_alert_email(*, owner_email: str, trace_id: str) -> AlertEmail` — subject
  "Reconnect your Google Calendar"; text/HTML bodies name the revoked connection and the trace id.

**Service (new `app/service/google_connection.py`)**

- `mark_revoked(database_url, *, now: datetime, trace_id: str) -> bool` — in one transaction:
  `set_status_if_connected(..., REVOKED)`; if that transitions, enqueue one `email`-channel
  outbox row (`type="alert"`, `recipient=owner_notification_email`, `email=asdict(
  to_google_reconnect_alert_email(...))`, key `alert:google-connection:{trace_id}`, retry policy
  `max_attempts=4`). Returns `True` on a transition (even when there is no notification email —
  the status is still marked revoked), `False` when already revoked/expired or never connected.
- `re_enqueue_pending_google_events(database_url, now: datetime) -> int` — wraps
  `outbox.re_enqueue_pending(database_url, channel="google_calendar", now)`.

**Sync handler (`CalendarSyncHandler`)**

- `on_revoked(self, row: OutboxRow, now: datetime) -> None` —
  `mark_revoked(self._database_url, now=now, trace_id=row.trace_id)`. The appointment stays
  `Pending` (no `on_retry`/`on_failed` bookkeeping is triggered).

**Connect flow**

- `connect_google_calendar(database_url, encryption_key, *, refresh_token, calendar_id="primary",
  now=None) -> GoogleConnection` — after the upsert to `connected`, calls
  `re_enqueue_pending_google_events(database_url, now or datetime.now(UTC))`.

**Jobs**

- `jobs.outbox.SyncHandler` protocol gains `on_revoked(self, row, now) -> None`.
- `_dispatch`: on `senders.GrantRevoked` from `sender.send`, `repo.mark_retry(database_url,
  row.id, attempts=0, next_attempt_at=now + _PARK_FOR, last_error=mask_pii(str(exc)))` (the row
  stays `pending`, parked ~365 days; no `on_retry`, no `on_failed`, no `mark_failed`), then
  `sync.on_revoked(row, now)` when a sync handler is registered, and return `"retried"` (no
  `OutboxRun` shape change).
- `jobs.busy_time.make_busy_reader_factory` and `jobs.event_status.make_reader_factory`: wrap the
  `refresh_access_token(...)` call; on `senders.GrantRevoked`, call
  `mark_revoked(database_url=database_url, now=datetime.now(UTC), trace_id=current_trace_id())`
  and return the already-existing "unavailable" reader (`lambda ...: None` /
  `lambda event_id: EventUnavailable()`).

## Files to change

- `app/integrations/senders.py` — add `GrantRevoked`.
- `app/integrations/google_calendar.py` — `refresh_access_token` maps `invalid_grant` → `GrantRevoked`.
- `app/repository/google_connection.py` — add `set_status_if_connected`.
- `app/repository/outbox.py` — add `re_enqueue_pending`.
- `app/mapping/email_service.py` — add `to_google_reconnect_alert_email`.
- `app/service/google_connection.py` (new) — `mark_revoked`, `re_enqueue_pending_google_events`.
- `app/service/calendar_sync.py` — add `CalendarSyncHandler.on_revoked`.
- `app/service/google_connect.py` — re-enqueue after reconnect.
- `app/jobs/outbox.py` — `SyncHandler.on_revoked`; dispatch parks `GrantRevoked`.
- `app/jobs/busy_time.py` — poll detects `GrantRevoked` → `mark_revoked`.
- `app/jobs/event_status.py` — poll detects `GrantRevoked` → `mark_revoked`.

Tests: `tests/test_google_reconnection.py` (new, the UC-004.AC2 test), plus additions to
`test_google_calendar.py`, `test_google_connection.py` (new), `test_calendar_sync.py`,
`test_outbox_sync_hooks.py`, `test_busy_time_job.py`, `test_event_status_job.py`,
`test_email_mapping.py`, and `test_google_connect_service.py`.

## Size

Files: 18 (11 source, 7 test files added/edited)
Diff lines: ~420 added/changed (tests included)

## Steps

```yaml
- id: S1
  title: Revocation signal and repository primitives
  depends_on: []
  files: [app/integrations/senders.py, app/integrations/google_calendar.py,
          app/repository/google_connection.py, app/repository/outbox.py]
  done_when: >
    A fake httpx token endpoint returning 400 {"error": "invalid_grant"} makes
    refresh_access_token raise senders.GrantRevoked (other 400s still PermanentFailure);
    set_status_if_connected reports True exactly on a connected→revoked transition; and
    re_enqueue_pending resets only the pending rows of the given channel.
- id: S2
  title: Reconnect alert mapping and the revocation service
  depends_on: [S1]
  files: [app/mapping/email_service.py, app/service/google_connection.py]
  done_when: >
    mark_revoked on a connected row sets connection_status=revoked and enqueues exactly one
    email-channel alert row keyed alert:google-connection:{trace_id}; a second call is a no-op
    (False, no row); re_enqueue_pending_google_events resets pending google_calendar rows.
- id: S3
  title: Outbox parking and reconnect re-enqueue
  depends_on: [S2]
  files: [app/jobs/outbox.py, app/service/calendar_sync.py, app/service/google_connect.py]
  done_when: >
    Dispatching a google_calendar row whose sender raises GrantRevoked leaves it pending with
    next_attempt_at far in the future, calls CalendarSyncHandler.on_revoked (revoked + alert),
    and never sets the appointment to Failed; connect_google_calendar re-enqueues pending
    google_calendar rows so a later drain creates the events.
- id: S4
  title: Poll detection of a revoked grant
  depends_on: [S2]
  files: [app/jobs/busy_time.py, app/jobs/event_status.py]
  done_when: >
    A busy_time or event_status run against a revoked grant marks the connection revoked (and
    enqueues the alert once) and reports a read miss/error instead of raising out of the run.
```

## Acceptance criteria

1. **UC-004.AC2** — Given the owner's Google authorisation is revoked, when the portal next
   calls Google, the owner receives an alert email and the settings page shows a "reconnect
   Google Calendar" banner; after reconnecting, pending events are created.

## Test plan

- `@pytest.mark.req("UC-004.AC2")` — `tests/test_google_reconnection.py`: seed a `connected`
  connection, settings with an owner notification email, one Booked appointment and its pending
  `google_calendar` outbox row; dispatch with a sender whose token refresh is scripted to fail
  with `GrantRevoked`. Assert the row is still `pending` (not `failed`), `connection_status` is
  `revoked`, one `email`-channel alert row exists, and `to_settings_view` renders
  `banner.kind == "reconnectGoogle"`. Then reconnect via `connect_google_calendar` and drain with
  a succeeding sender: assert `google_sync_status` becomes `Synced` with a `google_event_id`
  (pending events created).
- `refresh_access_token` → `GrantRevoked` on 400 `invalid_grant`: `test_google_calendar.py`;
  other 4xx remain `PermanentFailure`, 429/5xx `TemporaryFailure`.
- `set_status_if_connected` transition guard and `re_enqueue_pending` channel/status filter:
  `test_google_connection.py` / `test_outbox_repository.py`.
- `mark_revoked` exactly-once + no-email-still-marks-revoked: `test_google_connection.py`.
- Dispatcher parks on `GrantRevoked` (no `on_retry`/`on_failed`, row stays pending) and the
  `SyncHandler` protocol now exposes `on_revoked`: `test_outbox_sync_hooks.py`.
- `CalendarSyncHandler.on_revoked` marks revoked + enqueues one alert: `test_calendar_sync.py`.
- Poll detection (busy-time, event-status) marks revoked + yields the unavailable reader:
  `test_busy_time_job.py`, `test_event_status_job.py`.
- `to_google_reconnect_alert_email` body/subject: `test_email_mapping.py`.
- Reconnect re-enqueues pending google rows: `test_google_connect_service.py` (extended).

## Risks and assumptions

- **`invalid_grant` maps to `revoked` only.** Google reports an expired refresh token under the
  same `invalid_grant`, so this story never writes `expired`; the banner/alert treat both alike.
  If the product wants them distinguished later, that is a separate detection.
- **Only the calling row is parked.** The first refresh that returns `invalid_grant` parks its
  row and marks the connection revoked; other pending `google_calendar` rows (and new bookings
  made while revoked) then follow the pre-existing "not connected" retry path until the owner
  reconnects, at which point `re_enqueue_pending` resets every still-`pending` row. Rows that
  exhausted their 24 h window before a reconnect are left `failed` (their appointments are
  `Failed`), matching S-011.
- **Parking reports as `retried`.** To avoid widening `OutboxRun`/logs, the parked row is counted
  under the existing `retried` bucket (it is a far-future reschedule, not a failure).
- **No spec change.** The behaviour, the `connection_status` enum values and the `alert` email
  type already exist in UC-004, `consumers/google-calendar.md`, canonical.yaml and
  persistence.yaml, so nothing under `specs/` changes.

I chose **Status: ready**.