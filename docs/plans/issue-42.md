Status: ready

Use case: UC-004
Criteria: UC-004.AC3, UC-004.AC4
Pattern: P1, P2
Spec impact: none

## Summary
Add the owner settings service and the minimal O2 Settings screen: edit slot length
(15/30/45/60), business time zone (a select until first saved, then read-only) and the
business phone, each save audited. The BFF builds the full `to_settings_view`
(EX-WEB-16) and `to_settings_command` (EX-WEB-17), and field errors reuse EX-WEB-6.
The web app now keeps the CSRF token in memory and restores it from `GET /ui/api/session`.

## Interfaces

**`GET /ui/api/settings`** — owner only (401 missing/expired session; 403 wrong role).
200 body = `to_settings_view` (EX-WEB-16):
```json
{
  "banner": {"kind": "reconnectGoogle",
             "message": "Google Calendar is disconnected, so new bookings can't reach it. Reconnect it."},
  "google": {"status": "Disconnected", "calendar": "primary", "action": "Reconnect"},
  "settings": {
    "timeZone": "Europe/Amsterdam", "timeZoneLocked": true, "slotLengthMinutes": 30,
    "slotLengthOptions": [15, 30, 45, 60],
    "businessPhone": "01234 567890", "businessAddress": "1 Main Street, Amsterdam",
    "notificationEmail": "owner@example.com"
  },
  "flaggedCount": 2
}
```
`banner` is `null` when `connection_status` is `connected` or there is no connection row.
`google.action` is `"Reconnect"` when a `calendar_id` is present, else `"Connect"` with
`status "Not connected"`. With no settings row yet, `settings` renders `timeZone: ""`,
`timeZoneLocked: false`, `slotLengthMinutes: 30` (default, see Risks), empty strings for
phone/address/notificationEmail.

**`POST /ui/api/settings`** — owner only; requires the `X-CSRF-Token` header matching the
session (403 without it, enforced by `require_role`). Body = camelCase form fields:
```json
{"timeZone": "Europe/Amsterdam", "slotLengthMinutes": 45, "businessPhone": "01234 567890",
 "businessAddress": "1 Main Street, Amsterdam", "notificationEmail": "owner@example.com"}
```
200 → the same full `to_settings_view` (updated values). 422 → EX-WEB-6 shape:
```json
{"fieldErrors": {"slotLengthMinutes": "Choose an appointment length of 15, 30, 45 or 60 minutes."}}
```
or `{"fieldErrors": {"timeZone": "Choose a valid time zone."}}` (only on first save). 401/403
as above. Each save writes one `audit_log` row: `event_type="settings_change"`,
`actor_email` = the session's account, `detail` = JSON of `{field: {"old": x, "new": y}}`
for each changed field (time zone never changes after first save, so it is omitted).

**`GET /ui/api/session`** — now returns `{"email", "role", "csrfToken"}` for an
authenticated owner (adds `csrfToken`; 401/403 unchanged).

**Service** `app/service/settings.py`:
- `get_settings_view(database_url) -> SettingsViewData` with `settings: Settings | None`,
  `google_connection: GoogleConnection | None`, `flagged_count: int`.
- `update_settings(database_url, actor_email, command: SettingsCommand) -> Settings`;
  raises `InvalidSettings(errors: list[tuple[field, code]])` with codes `slot_length_minutes/invalid`
  and `business_timezone/invalid` (IANA zone via `ZoneInfo`, empty on first save).
  Read-only rule: when a row exists, the stored `business_timezone` is kept regardless of
  the command's value. `SettingsCommand` fields: `business_timezone`, `slot_length_minutes`,
  `business_phone`, `business_address`, `owner_notification_email`.

**Mapping** (added to `app/mapping/web_ui.py`):
- `to_settings_view(*, settings, google_connection, flagged_count)` — accepts the canonical
  models' `.model_dump()` dicts or `None`; matches EX-WEB-16 byte-for-byte.
- `to_settings_command(*, timeZone, slotLengthMinutes, businessPhone, businessAddress,
  notificationEmail)` — matches EX-WEB-17.
- `to_field_errors_view(errors)` — matches EX-WEB-6 (customer_name/customer_email/note) and
  adds the two settings entries above.

**Web** `web/src/lib/csrf.ts`: `setCsrfToken(token)` / `getCsrfToken()` over a module
variable (in memory, never `localStorage`). `login` and `fetchSession` call `setCsrfToken`;
`bffPost` (and any unsafe `bff` call) sends `X-CSRF-Token: getCsrfToken()` when a token is
present. `fetchSession`'s `OwnerSession` gains `csrfToken`.

## Files to change
- `app/repository/settings.py` — add `insert_settings(conn, s)` and `update_settings(conn, s)`.
- `app/repository/owner_settings.py` — new; `load_google_connection(conn)` and
  `count_flagged_upcoming(conn, now)` (Booked + flagged + `start_time >= now`).
- `app/service/settings.py` — new; `SettingsCommand`, `SettingsViewData`, `InvalidSettings`,
  `get_settings_view`, `update_settings` (validates, saves, writes `audit.record`).
- `app/mapping/web_ui.py` — add the three mapping functions above.
- `app/api/owner_settings.py` — new; `create_owner_settings_router` with GET/POST `/settings`.
- `app/api/auth.py` — `GET /session` also returns `csrfToken`.
- `app/main.py` — include `create_owner_settings_router` under `/ui/api`.
- `web/src/lib/csrf.ts` — new; in-memory CSRF token store.
- `web/src/lib/auth.ts` — store token on login and in `fetchSession`; extend `OwnerSession`.
- `web/src/lib/bff.ts` — add `X-CSRF-Token` on unsafe methods when a token is set.
- `web/src/screens/OwnerSettings.tsx` — new; O2 screen (time zone select→read-only, slot
  length select, phone, Save, saved notice, `fieldErrors`, EX-WEB-21 error state).
- `web/src/App.tsx` — route `/owner` index to `OwnerSettings`.

## Size
Files: 18 (12 code, 6 test), Diff lines: ~800 (the review-added CSRF store + session-token
+ reload-restore tests push this above the delivery-plan's 470).

## Steps
```yaml
- id: S1
  title: Settings repository and service
  depends_on: []
  files: [app/repository/settings.py, app/repository/owner_settings.py, app/service/settings.py]
  done_when: >-
    update_settings inserts/updates the single row, keeps the time zone on re-save, records
    an audit row, and get_settings_view reads settings + google_connection + flagged count
    (tests: tests/test_owner_settings.py).
- id: S2
  title: Settings and field-error mappings
  depends_on: [S1]
  files: [app/mapping/web_ui.py]
  done_when: >-
    EX-WEB-16/17/6 pass the generic runner byte-for-byte and dedicated tests pin
    timeZoneLocked/action/banner per connection state (tests/test_web_ui_mapping.py).
- id: S3
  title: Settings BFF routes and session CSRF token
  depends_on: [S2]
  files: [app/api/owner_settings.py, app/api/auth.py, app/main.py]
  done_when: >-
    GET/POST /ui/api/settings return 200/422 as specified, POST 403s without the CSRF header,
    saves write the audit row, and GET /ui/api/session returns csrfToken; a save after a
    simulated reload (token re-read from /session) succeeds (tests/test_owner_settings_api.py).
- id: S4
  title: Web CSRF token store and header
  depends_on: [S3]
  files: [web/src/lib/csrf.ts, web/src/lib/auth.ts, web/src/lib/bff.ts]
  done_when: >-
    login and fetchSession store the token, fetchSession restores it from /session on a
    reload, and unsafe bff calls send X-CSRF-Token (web/src/lib/auth.test.ts, bff.test.ts).
- id: S5
  title: O2 Settings screen and route
  depends_on: [S4]
  files: [web/src/screens/OwnerSettings.tsx, web/src/App.tsx]
  done_when: >-
    the screen loads the view, saves slot length/time zone/phone (sending all five fields,
    address+notificationEmail carried from the view), shows fieldErrors and the saved notice,
    and the time zone select becomes read-only after first save (OwnerSettings.test.tsx).
```

## Acceptance criteria
- **UC-004.AC3** — saving slot length 15/30/45/60 makes newly offered slots use it, on the
  hour/half-hour grid.
- **UC-004.AC4** — the time zone is set once (read-only after first save), all displayed
  times use it, and stored times remain UTC.

## Test plan
- UC-004.AC3: `tests/test_owner_settings_api.py` saves `slotLengthMinutes` (e.g. 30→45), then
  `GET /ui/api/settings` reflects 45 and `GET /ui/api/slots` offers 45-minute slots on the
  half-hour grid (reusing S-008's `compute_slots`); `tests/test_owner_settings.py` pins the
  enum guard (422 `slotLengthMinutes`) and the audit `old→new`.
- UC-004.AC4: `tests/test_owner_settings_api.py` first save sets `timeZone`, asserts
  `timeZoneLocked` flips true, a second save with a different zone is ignored (stored zone
  unchanged) and slot times are still rendered in that zone / stored as UTC; the reload
  test: login → `GET /ui/api/session` → `POST /ui/api/settings` with that `csrfToken` → 200.
- `tests/test_owner_settings_api.py` also covers: 401/403, the CSRF 403, 422 body shape, and
  the `audit_log` row (event_type, actor, detail).
- `tests/test_web_ui_mapping.py` + the generic EX-WEB-16/17/6 runner pin the mappings and the
  connection-state branches (revoked vs connected vs not-connected).
- Web: `web/src/lib/auth.test.ts` (session returns + stores csrfToken), `bff.test.ts`
  (X-CSRF-Token on unsafe methods), `OwnerSettings.test.tsx` (render, save, fieldErrors,
  read-only time zone, saved notice).

## Risks and assumptions
- Default slot length before first save is 30 (matches the S-003 seed and O2 wireframe);
  adjust if the business wants a different default. Field-error wording is new copy in the
  EX-WEB-6 style — the PO may reword, not re-shape.
- Time-zone options come from `Intl.supportedValuesOf("timeZone")` (fallback to a short
  curated list); no spec field lists them, so no spec edit is made.
- S-009 (booking form) also edits `mapping/web_ui.py`, `main.py` and `App.tsx` in parallel:
  this plan builds `to_field_errors_view` with both booking (EX-WEB-6) and settings entries
  so S-009 can reuse it; changes to `main.py`/`App.tsx` here are single additive lines.
- The "locked" rule is enforced service-side by keeping the stored time zone (not a new error
  code), avoiding an invented field-error message.