Status: ready

Use case: UC-004
Criteria: none
Pattern: P2
Spec impact: none

## Summary
Add the backend OAuth 2.0 connect flow behind the O2 "Connect" action: an owner-only
`GET /ui/api/google-calendar/connect` that 302-redirects to Google's consent screen
(requesting `calendar.events` + `calendar.freebusy`), an owner-only callback that
exchanges the authorisation code, and the write of a single `google_connection` row with
`calendar_id="primary"`, `connection_status="connected"` and the refresh token encrypted
at rest. The O2 screen that hosts the button is S-013; rendering the button and the
`/owner/google/callback` completion page is S-024, which depends on this story's
`?result=` contract.

## Interfaces

**Config** `app/config.py` — one new optional field (X5):
- `google_redirect_uri: str = ""` — the pre-registered OAuth redirect URI, read from
  `GOOGLE_REDIRECT_URI` (listed in `.env.example` as an empty placeholder).

**Integration** `app/integrations/google_calendar.py`:
- `GOOGLE_OAUTH_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"`.
- `authorization_url(*, client_id: str, redirect_uri: str, state: str) -> str` — the
  consent-screen URL with `client_id`, `redirect_uri`, `response_type=code`,
  `scope` = the space-joined `GOOGLE_CALENDAR_SCOPES`
  (`https://www.googleapis.com/auth/calendar.events https://www.googleapis.com/auth/calendar.freebusy`),
  `access_type=offline`, `prompt=consent` (so Google always returns a refresh token),
  and `state`, all percent-encoded via `urllib.parse.urlencode`.

**Repository** `app/repository/google_connection.py` (new):
- `upsert_google_connection(conn, *, calendar_id: str, oauth_refresh_token: str,
  connection_status: GoogleConnectionStatus) -> None` — insert, or on conflict on the
  `calendar_id` primary key update `oauth_refresh_token`/`connection_status`, in the
  caller's open transaction. (Read `load_google_connection` stays in
  `app/repository/owner_settings.py`.)

**Service** `app/service/google_connect.py` (new):
- `connect_google_calendar(database_url: str, encryption_key: str, *,
  refresh_token: str, calendar_id: str = "primary") -> GoogleConnection` — encrypt the
  refresh token with `secret_crypto.encrypt_secret`, upsert a row with
  `connection_status=GoogleConnectionStatus.CONNECTED`, and return the canonical model.

**BFF routes** `app/api/google_connect.py` (new), both owner-only via
`require_role("owner")` (401 missing/expired session, 403 wrong role):

- `GET /ui/api/google-calendar/connect`
  - 302 `Location: <authorization_url(..., state=session.csrf_token)>`.
  - 503 `{"status": 503, "title": "Google Calendar connect is not configured."}` when
    `google_client_id` or `google_redirect_uri` is empty.
- `GET /ui/api/google-calendar/callback?code=&state=&error=&scope=`
  - `error=<anything>` (e.g. `access_denied`) → 302 `Location: /owner/google/callback?result=denied`.
  - missing `state`, or `state` not equal to `session.csrf_token` (constant-time) →
    403 `{"detail": "Google sign-in did not match the session."}`, nothing written.
  - missing/empty `code` → 422 `{"detail": "Missing authorisation code."}`, nothing written.
  - `exchange_code(code=code, redirect_uri=settings.google_redirect_uri,
    client_id=settings.google_client_id,
    client_secret=settings.google_client_secret.get_secret_value())`; any
    `TemporaryFailure`/`PermanentFailure`, or a returned `refresh_token is None`, →
    302 `Location: /owner/google/callback?result=error`, nothing written.
  - otherwise `connect_google_calendar(...)` and → 302
    `Location: /owner/google/callback?result=connected`.

The callback's `result` values (`connected` | `denied` | `error`) are the contract S-024
renders; `exchange_code` and `authorization_url` are injected references so tests can fake
Google with `httpx.MockTransport`/monkeypatch without leaving the process.

## Files to change
- `app/config.py` — add `google_redirect_uri: str = ""`.
- `.env.example` — add `GOOGLE_REDIRECT_URI=`.
- `app/integrations/google_calendar.py` — `GOOGLE_OAUTH_AUTHORIZE_URL` + `authorization_url`.
- `app/repository/google_connection.py` — new; `upsert_google_connection`.
- `app/service/google_connect.py` — new; `connect_google_calendar`.
- `app/api/google_connect.py` — new; `create_google_connect_router` with the two routes.
- `app/main.py` — include `create_google_connect_router` under `/ui/api`.

Test files (belong to no step): `tests/test_google_connect.py` (endpoint + service +
authorization-URL tests) and `tests/test_config.py` (extend with a `google_redirect_uri`
default test).

## Size
Files: 9 (7 code/config + 2 test)
Diff lines: ~300

## Steps
```yaml
- id: S1
  title: Config setting and Google consent-screen URL
  depends_on: []
  files: [app/config.py, .env.example, app/integrations/google_calendar.py]
  done_when: >-
    Settings.google_redirect_uri is read from GOOGLE_REDIRECT_URI (default "") and
    authorization_url returns the expected consent URL — client_id/redirect_uri/
    response_type=code, space-joined calendar.events + calendar.freebusy scope,
    access_type=offline, prompt=consent, state — provable with a plain URL assertion.
- id: S2
  title: Connection repository upsert and connect service
  depends_on: [S1]
  files: [app/repository/google_connection.py, app/service/google_connect.py]
  done_when: >-
    connect_google_calendar encrypts the refresh token and upserts one google_connection
    row (calendar_id primary, status connected); the stored oauth_refresh_token is a
    Fernet token that decrypts back to the input and re-running the connect replaces the
    row rather than inserting a second — provable against Postgres.
- id: S3
  title: Connect/callback BFF routes and wiring
  depends_on: [S2]
  files: [app/api/google_connect.py, app/main.py]
  done_when: >-
    GET /connect 302s to the consent URL with state=session.csrf_token (503 when
    unconfigured); GET /callback stores the connected row and 302s to
    /owner/google/callback?result=connected on success, denied/error/403/422 on the
    respective failures, and 401/403 without an owner session — provable through
    TestClient with exchange_code monkeypatched.
```

## Acceptance criteria
1. **R-INT-5** — `/connect` redirects to Google's consent screen carrying the two scopes
   (`calendar.events`, `calendar.freebusy`), `response_type=code`, `access_type=offline`,
   `prompt=consent`, and `state` equal to the session's CSRF token.
2. **R-SEC-1 / R-SRC-5** — a successful callback stores one `google_connection` row with
   `calendar_id="primary"`, `connection_status="connected"`, and `oauth_refresh_token`
   encrypted at rest (stored value != the token Google returned, and `decrypt_secret`
   round-trips it); reconnecting updates the same row rather than creating a second.
3. **state integrity (P-ADR-009)** — a callback with a missing or mismatched `state` is
   403 and writes nothing; a missing `code` is 422 and writes nothing.
4. **error handling** — `error=access_denied` yields `result=denied`; a token-exchange
   failure or a missing `refresh_token` yields `result=error`, with no row written.
5. **X5** — `google_redirect_uri` is an optional, empty-by-default setting; an
   unconfigured connect (empty client id or redirect URI) returns 503, not a bad redirect.
6. **tooling / layering (P-ADR-006)** — the new modules sit in the existing
   `api`/`service`/`repository`/`integrations` layers; `ruff check .`,
   `ruff format --check .`, `lint-imports`, `spec_check` and `pytest -q` pass; no new
   dependency and no `.importlinter` change.

## Test plan
- AC1 — `test_google_connect.py::test_authorization_url_includes_scopes_and_state` and
  `test_connect_redirects_to_consent_url_with_session_state` (`@pytest.mark.req("P-ADR-004")`: the outbound-integration decision; R-INT-5 is not a citable id).
- AC2 — `test_connect_service_encrypts_and_upserts` and `test_reconnect_replaces_the_row`
  (`@pytest.mark.req("ADR-001")`: the Secret classification; R-SEC-1 is not a citable id): stored `oauth_refresh_token` is a Fernet token that
  `decrypt_secret` round-trips; row has `calendar_id="primary"` /
  `connection_status="connected"`; one row after two connects.
- AC3 — `test_callback_state_mismatch_403_and_no_row`, `test_callback_missing_code_422`
  (`@pytest.mark.req("P-ADR-009")`).
- AC4 — `test_callback_error_param_denied`, `test_callback_exchange_failure_result_error`,
  `test_callback_missing_refresh_token_result_error` (no row written in each).
- AC5 — `tests/test_config.py::test_google_redirect_uri_defaults_empty`
  (`@pytest.mark.req("X5")`) and `test_connect_503_when_unconfigured`.
- AC6 — exercised by CI (`ruff`, `lint-imports`, `spec_check`, `pytest -q`).

## Risks and assumptions
- **`state` = session CSRF token.** No schema change: `state` is the session's existing
  `csrf_token`, verified constant-time on the callback. A fresh nonce would need a
  `state` column/migration — a storage decision, not a code tweak — so it is not done here.
- **Redirect target is the SPA route.** The callback 302s to the relative
  `/owner/google/callback?result=…` (already a placeholder in `web/src/App.tsx`), assuming
  SPA and BFF share one origin (P-ADR-003, ADR-003). S-024 renders the Connect button and
  the completion page; this story only defines the `result` contract it consumes.
- **`google_redirect_uri` is optional/empty by default**, like the other Google OAuth
  settings, so the `Settings(database_url=...)` config tests still build; an unconfigured
  connect returns 503 rather than a bad redirect.
- Read `load_google_connection` stays in `app/repository/owner_settings.py`; only the new
  write moves to its own module, per the parallel-planning isolation note.

Status chosen: ready