Status: ready

Use case: UC-004
Criteria: none
Pattern: P1, P2
Spec impact: none

## Summary
Complete the O2 Settings screen in the web UI only. S-013 already built the BFF
(`GET`/`POST /ui/api/settings`), the `to_settings_view`/`to_settings_command`/field-error
mappings, and the per-field audit; S-014 built the connect/callback backend. This story
renders what those expose: the editable business address and notification email fields,
the "Connected · primary" status line and reconnect banner from connection_status
(EX-WEB-16), the "Appointments to check (N)" section with its "Nothing to check." empty
state, and the `/owner/google/callback?result=…` completion page S-014 deferred here.
Each save stays audited by the existing settings service — no backend change.

## Interfaces

The HTTP contract is unchanged and already exists (restated only as context for the DOM
tests): `GET /ui/api/settings` returns the EX-WEB-16 view
(`banner: {kind, message} | null`, `google: {status, calendar, action}`, `settings` with
`businessAddress`/`notificationEmail`, `flaggedCount`); `POST /ui/api/settings` accepts the
five EX-WEB-17 fields and returns the updated view or a 422 EX-WEB-6 `{fieldErrors}`;
`GET /ui/api/google-calendar/connect` 302-redirects to Google's consent screen (S-014).
The new surface is the rendered DOM, which the tests are written against.

**`OwnerSettings` (web/src/screens/OwnerSettings.tsx), added in the wireframe's order:**
- A "Google Calendar" `<h2>` section with a status line whose text is `google.status`
  plus, when `google.calendar` is non-empty, `" · " + calendar` — e.g. "Connected · primary",
  "Disconnected · primary", or "Not connected". Below it, one link to
  `/ui/api/google-calendar/connect` whose accessible name is "Reconnect" when
  `google.action === "Reconnect"` and "Connect Google Calendar" when it is "Connect".
- When `banner` is non-null, an `role="alert"` banner showing `banner.message` verbatim and
  a "Reconnect Google Calendar" link to `/ui/api/google-calendar/connect`, above the Google
  section.
- Two new editable fields under "Business details": a text field labelled "Address" and an
  email field labelled "Daily update and alerts to", initialised from
  `view.settings.businessAddress` / `notificationEmail`. Save posts all five EX-WEB-17
  fields with the *edited* `businessAddress`/`notificationEmail` and, on success, re-renders
  the returned view; a 422 renders the EX-WEB-6 `fieldErrors` (unchanged).
- An "Appointments to check" `<h2>` whose text is "Appointments to check" when
  `flaggedCount === 0` and "Appointments to check (N)" otherwise; when `flaggedCount === 0`
  it shows the "Nothing to check." paragraph. (The flagged *list* itself is S-015.)

**`GoogleCallback` (web/src/screens/GoogleCallback.tsx), routed at `/owner/google/callback`:**
- Reads `result` from `useSearchParams()` and renders an `<h1>` (keeps the `screens.md`
  route test in App.test.tsx green).
- `connected` → a `role="status"` notice "Google Calendar connected."; `denied` → an
  `role="alert"` message "You did not connect Google Calendar."; `error` or any other/missing
  value → "Something went wrong connecting Google Calendar. Please try again."
- Every state shows a "Back to settings" link to `/owner`.

## Files to change
- `web/src/screens/OwnerSettings.tsx` — add the address + notification email fields (state,
  init, post), the Google status/banner/action section, and the flagged-count section with
  the empty state.
- `web/src/screens/OwnerSettings.test.tsx` — extend (test file, below) for the new fields
  and sections; update the existing "posts all five fields" test to edit address/email.
- `web/src/screens/GoogleCallback.tsx` — new; the `?result=` completion page.
- `web/src/screens/GoogleCallback.test.tsx` — new; test file for the three result states.
- `web/src/App.tsx` — replace the `/owner/google/callback` placeholder with `GoogleCallback`.

## Size
Files: 5 (3 changed + 2 new; 2 are test files)
Diff lines: ~280

## Steps
```yaml
- id: S1
  title: Complete the O2 settings screen (fields, Google status, flagged count)
  depends_on: []
  files: [web/src/screens/OwnerSettings.tsx]
  done_when: >-
    OwnerSettings renders the editable "Address" and "Daily update and alerts to" fields
    from the view, posts their edited values on save, shows the banner + "Connected ·
    primary"-style status line + Connect/Reconnect link, and the "Appointments to check
    (N)" / "Nothing to check." states — provable via OwnerSettings.test.tsx with
    bffGet/bffPost mocked.
- id: S2
  title: Google callback completion page and route
  depends_on: [S1]
  files: [web/src/screens/GoogleCallback.tsx, web/src/App.tsx]
  done_when: >-
    /owner/google/callback?result=connected|denied|error renders the matching notice and
    a "Back to settings" link, and App.tsx routes it instead of the placeholder —
    provable via GoogleCallback.test.tsx and the screens.md route test in App.test.tsx.
```

## Acceptance criteria
1. **EX-WEB-16** — the screen renders the reconnect `banner` (message + "Reconnect Google
   Calendar" link) only when `connection_status` is not `connected`; renders the status
   line and Connect/Reconnect action from `google`; and renders "Appointments to check (N)"
   from `flaggedCount`, or "Nothing to check." when it is 0.
2. **EX-WEB-17** — "Address" and "Daily update and alerts to" are editable; Save posts all
   five fields with the edited `businessAddress`/`notificationEmail`; a 422 shows the
   EX-WEB-6 `fieldErrors`; a successful save shows the updated view.
3. **P-ADR-008** — the Connect/Reconnect actions and the `/owner/google/callback`
   completion page match the O2 states fixed in `screens.md` (connected/denied/error
   notice + "Back to settings").
4. **X2** — each save is audited: no new code; S-013's `update_settings` already writes one
   `settings_change` audit row covering `business_address` and `owner_notification_email`
   (re-verified by the existing backend test, not regressed here).
5. **NFR-6** — the new fields and regions carry visible labels/roles and pass the app's
   axe accessibility check.

## Test plan
- AC1 — `OwnerSettings.test.tsx`: renders the banner and its link when `banner` is set;
  renders "Connected · primary" + "Reconnect" link (and "Connect Google Calendar" when
  `action === "Connect"` and `calendar === ""`); renders "Appointments to check (2)" when
  `flaggedCount: 2` and "Nothing to check." when `flaggedCount: 0`.
- AC2 — `OwnerSettings.test.tsx`: the address/email fields render the view's values; Save
  posts the edited address/email with the other three fields; a rejected save shows the
  EX-WEB-6 message (already pinned).
- AC3 — `GoogleCallback.test.tsx` (tagged `[P-ADR-008]`): `result=connected` → status
  notice + back link; `result=denied` → denied message + back link; `result=error` (and
  missing) → failure message + back link. App.test.tsx `screens.md` route test still
  renders an `<h1>`.
- AC4 — already covered by `tests/test_owner_settings_api.py` /
  `tests/test_owner_settings.py` (S-013); no new test, listed so the engineer does not
  re-implement audit.
- AC5 — App.test.tsx `NFR-6` axe scan over `/owner` (and the callback route) has no
  violations.

## Risks and assumptions
- **S-013 already built the backend and mapping**, so this story is web-only and smaller
  than plan.yaml's "8 files / 380 lines" estimate (those were drawn up before S-013 landed
  with the full EX-WEB-16/17 cycle).
- **Button/notice wording not fully fixed by EX-WEB-16.** The view fixes `google.action`
  ("Connect"/"Reconnect") but not every visible label; "Connect Google Calendar" (wireframe
  O2 "not connected yet" state), the banner's "Reconnect Google Calendar", and the
  denied/error callback messages are chosen from screens.md's O2 wireframe and its states,
  and are treated as the contract above.
- **The Connect/Reconnect action is a link, not a `bffGet` call**, because the endpoint
  returns a 302 to Google and `bffGet` expects JSON; also no CSRF header is needed for a GET.
- **Out of scope** (not named by the story or EX-WEB-16): the flagged *list* items and the
  explanatory note (S-015), the "Log out" and "Privacy requests" links, and the
  reconnect/revocation logic that sets `connection_status` (S-025).
- Hosting SPA and BFF on one origin (already assumed by S-014) so `/owner/google/callback`
  and `/ui/api/google-calendar/connect` are relative links.

Status chosen: ready