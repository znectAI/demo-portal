Status: ready

Use case: UC-004
Criteria: UC-004.AC3, UC-004.AC4
Pattern: P1, P2
Spec impact: none

## Summary
Add the owner-settings service (P1 read + P2 command) that loads and saves the single
`settings` row, audits every save, and maps the full `to_settings_view` (EX-WEB-16: banner,
google, all five settings, flagged count, from settings/google_connection/appointments) and
`to_settings_command` (EX-WEB-17). Expose `GET`/`POST /ui/api/settings` behind
`require_role("owner")`, and build the minimal O2 screen (slot length, time zone
select-until-first-saved, business phone). The web app stores the login CSRF token in memory and
sends `X-CSRF-Token` on unsafe requests. Address/notification-email rendering, the reconnect
banner and the flagged list are S-024.

## Interfaces

Repository (only this layer imports SQLAlchemy):
- `app/repository/settings.py` (extend) — `save_settings(conn, settings: Settings) -> None`:
  `UPDATE settings` (single row, no `WHERE`); `INSERT` when `rowcount == 0`.
- `app/repository/google_connection.py` (new) — `load_google_connection(conn) ->
  GoogleConnection | None` via `google_connection_from_row`.
- `app/repository/appointments.py` (new) — `count_flagged_appointments(conn) -> int`
  (`SELECT count(*) WHERE flagged = true`).

Service `app/service/settings.py` (new):
- `get_settings(database_url) -> Settings | None`; `get_google_connection(database_url) ->
  GoogleConnection | None`; `get_flagged_count(database_url) -> int`.
- `class TimeZoneLocked(Exception)`.
- `update_settings(database_url, *, actor_email: str, command: Settings) -> Settings` — load the
  current row; if it exists with non-empty `business_timezone` and `command.business_timezone !=
  current.business_timezone`, raise `TimeZoneLocked`. Else write the row and, same transaction,
  `audit.record(conn, actor_email=..., event_type=AuditEventType.SETTINGS_CHANGE, detail=...)`
  where `detail = json.dumps({f: {"old": old, "new": new} for f in changed}, sort_keys=True)`
  (`old = None` on first save). Returns the saved `Settings`.

Mapping `app/mapping/web_ui.py` (extend):
- `to_settings_view(settings: Settings | None, google_connection: GoogleConnection | None,
  flagged_count: int) -> dict` (EX-WEB-16). `banner` present only when `connection_status` is
  revoked/expired = `{"kind": "reconnectGoogle", "message": "Google Calendar is disconnected, so
  new bookings can't reach it. Reconnect it."}`. `google`: connected →
  `{"status":"Connected","calendar":<id>,"action":"Reconnect"}`; revoked/expired →
  `{"status":"Disconnected","calendar":<id>,"action":"Reconnect"}`; `None` →
  `{"status":"Not connected","calendar":"","action":"Connect"}`. `settings` keys `timeZone`,
  `timeZoneLocked` (`business_timezone != ""`), `slotLengthMinutes`, `slotLengthOptions`
  `[15,30,45,60]`, `businessPhone`, `businessAddress`, `notificationEmail`; when `settings is
  None`, default `{"timeZone":"","timeZoneLocked":false,"slotLengthMinutes":30,
  "slotLengthOptions":[15,30,45,60],"businessPhone":"","businessAddress":"",
  "notificationEmail":""}`. Plus `flaggedCount`.
- `class SettingsCommandError(Exception)` with `.field_errors: dict[str, str]`.
- `to_settings_command(payload: Mapping[str, Any]) -> Settings` (EX-WEB-17) — reads the camelCase
  keys; on failure raises `SettingsCommandError` with camelCase `fieldErrors`: `timeZone`
  non-empty valid IANA ("Choose a time zone."); `slotLengthMinutes` ∈ {15,30,45,60} ("Choose a
  slot length of 15, 30, 45 or 60 minutes."); `businessPhone` non-empty ("Enter the business
  phone number customers can call."); `notificationEmail` empty-or-valid email ("Enter a valid
  email address, like name@example.com."). `businessAddress` passes through.

API `app/api/settings_bff.py` (new) + `app/main.py` (wire) — `create_settings_bff_router(settings)`,
routes `Depends(require_role("owner"))`:
- `GET /ui/api/settings` → `200` EX-WEB-16 view from the three reads.
- `POST /ui/api/settings` → five camelCase fields; `to_settings_command` →
  `update_settings(actor_email=session.account_email)` → `200` refreshed EX-WEB-16 view.
  `SettingsCommandError` → `422` `application/problem+json` `{"fieldErrors": {…}}`;
  `TimeZoneLocked` → `422` `{"fieldErrors": {"timeZone": "The business time zone was already set
  and can't be changed here."}}`. No/expired session `401`; CSRF mismatch or wrong role `403`.

Web:
- `web/src/lib/csrf.ts` (new) — in-memory `setCsrfToken`/`getCsrfToken`/`clearCsrfToken`
  (module variable, never localStorage).
- `web/src/lib/bff.ts` (extend) — `request()` adds `X-CSRF-Token` (when set) on
  POST/PUT/PATCH/DELETE.
- `web/src/screens/OwnerLogin.tsx` (extend) — store `result.csrfToken` before `navigate`.
- `web/src/screens/OwnerSettings.tsx` (new) — `bffGet<SettingsView>("/settings")`; slot-length
  select + time-zone select (read-only text when locked) + phone field; submit all five via
  `bffPost`; render `fieldErrors` and "Settings saved".
- `web/src/App.tsx` (extend) — `/owner` index becomes `<OwnerSettings />`.

## Files to change
- `app/repository/settings.py` — `save_settings` (extend).
- `app/repository/google_connection.py` — `load_google_connection` (new).
- `app/repository/appointments.py` — `count_flagged_appointments` (new).
- `app/service/settings.py` — reads + `update_settings`/`TimeZoneLocked` (new).
- `app/mapping/web_ui.py` — `to_settings_view`, `to_settings_command`, `SettingsCommandError` (extend).
- `app/api/settings_bff.py` — the two owner routes (new).
- `app/main.py` — register the settings router (extend).
- `web/src/lib/csrf.ts` (new); `web/src/lib/bff.ts` (extend).
- `web/src/screens/OwnerLogin.tsx` (extend); `web/src/screens/OwnerSettings.tsx` (new);
  `web/src/App.tsx` (extend).

Test files (no step): `tests/test_settings_service.py`, `tests/test_settings_api.py`,
`tests/test_web_ui_mapping.py` (extend), `web/src/screens/OwnerSettings.test.tsx`,
`web/src/lib/bff.test.ts` (extend), `web/src/screens/OwnerLogin.test.tsx` (extend).

## Size
Files: 18 (12 source + 6 test)
Diff lines: ~520

## Steps
```yaml
- id: S1
  title: Settings, Google-connection and flagged reads/writes
  depends_on: []
  files: [app/repository/settings.py, app/repository/google_connection.py, app/repository/appointments.py]
  done_when: save_settings inserts then updates, load_google_connection maps the row, and
    count_flagged_appointments counts flagged rows against the migrated Postgres.
- id: S2
  title: Settings service with audit and time-zone lock
  depends_on: [S1]
  files: [app/service/settings.py]
  done_when: update_settings upserts and audits SETTINGS_CHANGE with old/new detail for changed
    fields, raises TimeZoneLocked on a second differing time zone, and reads return None/0 when absent.
- id: S3
  title: Settings view + command mappings (EX-WEB-16 / EX-WEB-17)
  depends_on: [S2]
  files: [app/mapping/web_ui.py]
  done_when: to_settings_view produces the EX-WEB-16 example byte-for-byte plus connected/expired/
    not-connected/no-settings variants; to_settings_command renames the fields and raises field errors.
- id: S4
  title: Owner settings BFF and wiring
  depends_on: [S3]
  files: [app/api/settings_bff.py, app/main.py]
  done_when: GET returns the EX-WEB-16 view; POST saves and returns the refreshed view, rejects
    401/403, and returns 422 fieldErrors for command and locked-time-zone errors.
- id: S5
  title: CSRF token plumbing and the O2 screen
  depends_on: [S4]
  files: [web/src/lib/csrf.ts, web/src/lib/bff.ts, web/src/screens/OwnerLogin.tsx, web/src/screens/OwnerSettings.tsx, web/src/App.tsx]
  done_when: login stores the token, unsafe bff calls send X-CSRF-Token, and OwnerSettings renders
    the three fields, submits all five, shows fieldErrors and "Settings saved".
```

## Acceptance criteria
1. **UC-004.AC3** — saving slot length 15/30/45/60 persists it; the next slot list offers slots
   of that length starting on the hour/half-hour.
2. **UC-004.AC4** — saving the time zone once persists the IANA name; times are then shown in
   that zone; a second save with a different zone is refused (read-only); slot times stay UTC.

## Test plan
- UC-004.AC3 — `tests/test_settings_api.py::test_saved_slot_length_changes_offered_slots`
  (`req("UC-004.AC3")`): POST slotLengthMinutes 45 + a zone, GET /ui/api/slots, assert times are
  45 min apart, every start `:00`/`:30`; `test_settings_service.py::test_update_writes_slot_length`.
- UC-004.AC4 — `tests/test_settings_api.py::test_saved_timezone_shapes_slot_times`
  (`req("UC-004.AC4")`): POST `America/New_York`, assert the settings row stores that name, the
  slots render NY-local `HH:MM` and computed slots are aware-UTC; `test_update_refuses_second_timezone`
  (422 `fieldErrors.timeZone`); `test_web_ui_mapping.py` asserts `timeZoneLocked` after first save.
- Mappings — `test_web_ui_mapping.py` dedicated tests citing `EX-WEB-16`/`EX-WEB-17` (skip the
  generic runner): the revoked example byte-for-byte, connected/expired/not-connected/no-settings,
  and command validation field errors.
- Audit — `test_settings_service.py::test_save_audits_settings_change` (event_type
  `settings_change`, actor email, `detail` old/new).
- Web — `bff.test.ts` (CSRF header), `OwnerLogin.test.tsx` (`setCsrfToken`),
  `OwnerSettings.test.tsx` (`[UC-004.AC3]`/`[UC-004.AC4]`) for the select/read-only zone, phone,
  submit-all-five and saved notice.

## Risks and assumptions
- **No settings seed and no surrogate key**: first save `INSERT`s the row; before that,
  `GET /ui/api/settings` returns defaults and the slot list still 500s (S-008's known behaviour).
  "First saved" = non-empty `business_timezone` (hence `timeZoneLocked`).
- **Address/notification email are S-024**: the command stores all five (EX-WEB-17) but S-013
  validates only zone, slot length and phone (+ empty-or-valid email); first save stores empty
  address/email for S-024 to complete.
- **EX-WEB-6 is S-009's**: S-013 emits the same `fieldErrors` shape from `to_settings_command`
  under settings field names and never cites `EX-WEB-6`, avoiding the parallel conflict.
- **Parallel S-009** edits `app/main.py`, `web/src/App.tsx` and the BFF: S-013's changes are one
  `include_router`, one route line, and a new `settings_bff.py` (no edit to `web_bff.py`).
- `App.test.tsx` only checks `/owner` has a non-empty h1; `OwnerSettings` keeps one, and its own
  tests mock `/ui/api/settings`.
- Time-zone select list is UI content (a small fixed IANA list); AC4's proof is the persisted
  name read back by the slot list. Banner/google/status strings are pinned from EX-WEB-16 and
  screens.md; "Not connected" is inferred from the wireframe.
- UTC-storage half of AC4 is already proven by S-008/S-010; S-013 re-asserts the stored IANA
  value and zone-correct display.

Status chosen: ready.