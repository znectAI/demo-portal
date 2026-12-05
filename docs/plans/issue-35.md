Status: ready

Use case: UC-004
Criteria: UC-004.AC1, UC-004.AC5
Pattern: X3
Spec impact: none

## Summary
Build the owner-login backend (password hashed with Argon2id + TOTP, 5-attempt 15-minute
lockout, 8-hour server-side sessions) as the X3 reference implementation, the O1 login screen
with EX-WEB-13/14/15, and the one-off `create-owner` command that provisions the first account
and shows the authenticator QR/secret once. Serves UC-004.AC1 and UC-004.AC5; settings screens
and Google connect stay with S-013/S-014.

## Interfaces

Service — `app/service/owner_auth.py` (no FastAPI/SQLAlchemy imports):
- Constants: `MIN_PASSWORD_LENGTH = 12`, `LOCKOUT_ATTEMPTS = 5`, `LOCKOUT_MINUTES = 15`,
  `SESSION_IDLE_HOURS = 8`, `SESSION_ABSOLUTE_DAYS = 7`.
- Errors (all `class AuthError(Exception)`): `InvalidCredentials`, `Locked` (`.until: datetime`),
  `OwnerAlreadyExists`, `PasswordTooShort` (`.minimum: int = 12`).
- `hash_password(password: str) -> str` / `verify_password(password_hash: str, password: str)
  -> bool` — Argon2id, memory 64 MiB, time cost 3, parallelism 1.
- `login(database_url: str, email: str, password: str, code: str, now: datetime) -> tuple[str,
  str]` — returns `(session_id, csrf_token)`; `session_id = secrets.token_urlsafe(32)`. Raises
  `Locked` when `locked_until > now`, else `InvalidCredentials` on wrong email/password/code
  (one message; never which part). Each failure increments `failed_login_count`; reaching 5 sets
  `locked_until = now + 15m` and resets the count. Success resets the count, creates the session,
  and audits the login (X2 → `audit_log`, `event_type` = `login`).
- `create_owner(database_url: str, email: str, password: str, now: datetime) -> OwnerCreation` —
  `OwnerCreation(email, totp_secret, provisioning_uri)`. Raises `OwnerAlreadyExists` (an account
  exists) or `PasswordTooShort` (under 12).
- `get_authenticated_session(database_url: str, session_id: str, now: datetime) -> Session |
  None` — `Session(account_email, role, csrf_token)`. `None` when the id is unknown, or past the
  8-hour idle (`last_seen_at`) or 7-day absolute (`created_at`) limits; a valid session has its
  `last_seen_at` refreshed.

Repository (SQLAlchemy owner; service passes an opaque `conn` from the transaction manager):
- `app/repository/db.py`: `transaction(database_url: str)` context manager (commit on success,
  rollback on error).
- `app/repository/tables.py`: add `sessions` table (platform infra, like the outbox — not a
  canonical entity): `id_hash` text PK (SHA-256 hex of the opaque session id), `account_email`
  text, `role` text, `csrf_token` text, `created_at` timestamptz, `last_seen_at` timestamptz.
- `app/repository/owners.py`: `load_account(conn, email) -> OwnerAccount | None`,
  `insert_account(conn, account) -> None`,
  `update_login_failure(conn, email, *, failed_login_count, locked_until) -> None`.
- `app/repository/sessions.py`: `SessionRow(id_hash, account_email, role, csrf_token,
  created_at, last_seen_at)`; `create_session`, `load_session(conn, id_hash) -> SessionRow |
  None`, `touch_session(conn, id_hash, last_seen_at)`.
- `app/repository/audit.py`: `record(conn, *, actor_email: str, event_type: AuditEventType,
  detail: str | None = None) -> None` — fills `occurred_at` (now, UTC) and `trace_id` from
  `observability.current_trace_id()`.

Mapping — `app/mapping/web_ui.py`:
- `to_login_error_view(outcome: str, *, locked_until: datetime | str | None = None, timezone: str
  = "Europe/Amsterdam", trace_id: str | None = None) -> dict` — returns, byte-for-byte,
  EX-WEB-13 (`invalid`), EX-WEB-14 (`locked`, message shows `locked_until` as local `HH:MM` and
  `reference` = first 8 chars of `trace_id`) and EX-WEB-15 (`sessionExpired`).

BFF — `app/api/auth.py` (mounted under `/ui/api` from `app/main.py`):
- `POST /ui/api/login`, body `{"email", "password", "code"}`: `200` `{"email", "role":
  "owner", "csrfToken"}` + `Set-Cookie: session=<session_id>; HttpOnly; Secure; SameSite=Lax;
  Path=/`; `401` `{"error": {…EX-WEB-13…}}` for `InvalidCredentials`, `401` `{"error":
  {…EX-WEB-14…}}` for `Locked` (timezone defaults to Europe/Amsterdam until S-013 persists the
  real zone).
- `GET /ui/api/session` (guarded by `require_role("owner")`): `200` `{"email", "role"}`; `401`
  when there is no/expired session.
- `require_role(role: str)` dependency: reads the `session` cookie → service
  `get_authenticated_session`; `401` on `None`; on unsafe methods requires header
  `X-CSRF-Token` matching the session's `csrf_token`, else `403`.

CLI — `app/cli.py` (run as `python -m app.cli create-owner --email <email>`):
- `create_owner_cmd(email, password, database_url, out: TextIO) -> int` — creates the account,
  prints the otpauth URI + secret + QR (segno) once; nonzero exit + message on `PasswordTooShort`
  / `OwnerAlreadyExists`. `main(argv=None) -> int` prompts for the password and dispatches.

Web — under `web/src`:
- `lib/auth.ts`: `login(email, password, code) -> Promise<{csrfToken}>` (sends `traceparent`,
  throws a typed `LoginError {kind, reference?, message}` parsed from `{"error": …}`);
  `fetchSession() -> Promise<{email, role} | null>` (null on 401).
- `components/RequireAuth.tsx`: `RequireAuth({children})` — calls `fetchSession`, redirects to
  `/owner/login` (with `?expired=1` when a cookie existed and was rejected) or renders children.
- `screens/OwnerLogin.tsx`: the O1 form (email/password/code); shows EX-WEB-13 on `invalid`,
  EX-WEB-14 (with reference) on `locked`, EX-WEB-15 as a notice when `?expired=1`; navigates to
  `/owner` on success. `App.tsx` wires the real O1 route and wraps the `/owner` routes in
  `RequireAuth`.

## Files to change
- `requirements.txt` — add `argon2-cffi`, `pyotp`, `segno` (X3 binding).
- `app/repository/db.py` — add the `transaction(database_url)` context manager.
- `app/repository/tables.py` — add the `sessions` table (platform infra, not in persistence.yaml).
- `migrations/versions/0003_sessions.py` — `revision="0003"`, `down_revision="0002"` (after S-004's outbox migration); create `sessions`.
- `app/repository/owners.py`, `app/repository/sessions.py`, `app/repository/audit.py` — as above.
- `app/service/owner_auth.py` — login, create_owner, session validation, hashing/TOTP.
- `app/api/auth.py` — login/session routes + `require_role`.
- `app/mapping/web_ui.py` — `to_login_error_view` (EX-WEB-13/14/15).
- `app/main.py` — include the auth router.
- `app/cli.py` — the `create-owner` command + `main`.
- `web/src/lib/auth.ts`, `web/src/screens/OwnerLogin.tsx`,
  `web/src/components/RequireAuth.tsx`, `web/src/App.tsx` — O1 screen + owner auth guard.

Tests (own no step): `tests/test_owner_auth.py`, `tests/test_create_owner.py`,
`tests/test_consumer_examples.py` (generic EX-WEB example runner), `web/src/screens/OwnerLogin.test.tsx`.

## Size
Files: 20 (16 source/config + 4 test)
Diff lines: ~560

## Steps
```yaml
- id: S1
  title: Sessions table, migrations and repository write path
  depends_on: []
  files: [requirements.txt, app/repository/db.py, app/repository/tables.py,
          migrations/versions/0003_sessions.py, app/repository/owners.py,
          app/repository/sessions.py, app/repository/audit.py]
  done_when: alembic upgrade head creates `sessions`; owner insert/load, session
    create/load/touch, and audit insert (occurred_at + trace_id filled) pass against Postgres.
- id: S2
  title: Auth service — hashing, TOTP, login lockout, sessions, create_owner
  depends_on: [S1]
  files: [app/service/owner_auth.py]
  done_when: service tests pass — login success/failure, 5-attempt lock (6th refused while
    locked, accepted after), 8h/7d session validation, create_owner happy/short/second.
- id: S3
  title: BFF login/session routes and the login error mappings
  depends_on: [S2]
  files: [app/api/auth.py, app/mapping/web_ui.py, app/main.py]
  done_when: HTTP tests pass — POST /ui/api/login 200/401, GET /ui/api/session 200/401,
    require_role CSRF 403; to_login_error_view + the generic runner prove EX-WEB-13/14/15.
- id: S4
  title: create-owner command
  depends_on: [S2]
  files: [app/cli.py]
  done_when: test_create_owner passes — creates the account and prints QR/secret once, refuses
    a short password and a second account.
- id: S5
  title: O1 login screen and owner auth guard
  depends_on: [S3]
  files: [web/src/lib/auth.ts, web/src/screens/OwnerLogin.tsx,
          web/src/components/RequireAuth.tsx, web/src/App.tsx]
  done_when: OwnerLogin.test.tsx passes — form renders and submits, EX-WEB-13/14/15 messages
    show, success navigates to /owner, and RequireAuth redirects an unauthenticated visitor.
```

## Acceptance criteria
- **UC-004.AC1** — correct password + valid TOTP code logs the owner in (session cookie set) and
  a guarded request (`GET /ui/api/session`, the `/owner` surface) is authorised; 5 failed
  attempts lock the account for 15 minutes; after 8 hours without activity the owner must log in
  again. ← R-AC-23 / NFR-8.
- **UC-004.AC5** — with no owner account, `create-owner` with an email and a ≥12-char password
  creates the account and shows the QR + secret once; a shorter password is refused; a second
  account is refused. (CR-2)
- **NFR-8** — password 12+ + TOTP, 15-minute lockout after 5 failures, 8-hour session, verified
  by the same tests.
- **EX-WEB-13 / EX-WEB-14 / EX-WEB-15** — `to_login_error_view` returns the exact `kind`,
  `message` and (locked only) `reference` from web-ui.md.

## Test plan
- UC-004.AC1 — `tests/test_owner_auth.py::test_login_success_authorises_owner`
  (`@pytest.mark.req("UC-004.AC1")`), `::test_five_failed_attempts_lock_for_15_minutes`,
  `::test_eight_hour_idle_expires_session` (service `now` injected; the HTTP half re-checks
  `/ui/api/session` 200→401).
- UC-004.AC5 — `tests/test_create_owner.py::test_creates_account_and_shows_secret_once`,
  `::test_short_password_refused`, `::test_second_account_refused`
  (`@pytest.mark.req("UC-004.AC5")`).
- NFR-8 — the same lock/session tests carry `@pytest.mark.req("NFR-8")`.
- EX-WEB-13/14/15 — `tests/test_consumer_examples.py` loads `specs/architecture/consumers/*.md`
  (must contain the literal path `architecture/consumers` so spec_check treats it as the generic
  runner), runs each example whose `app.mapping` function exists and asserts input→output;
  unimplemented mappings are skipped until their stories. This also keeps spec_check green once
  `app/mapping/web_ui.py` exists.
- Web — `web/src/screens/OwnerLogin.test.tsx` titles `[UC-004.AC1]`; renders the three
  EX-WEB messages and the success navigation.

## Risks and assumptions
- **Sessions are X3 platform infrastructure**, like the outbox: they are specified by X3 +
  P-ADR-009, so the `sessions` table is not added to `canonical.yaml`/`persistence.yaml` and no
  ADR/spec edit is needed (`Spec impact: none`). If the reviewer wants sessions documented next
  to the outbox note in persistence.yaml, that is an architecture change, not this story.
- **TOTP/QR/Argon2 dependencies** (`argon2-cffi`, `pyotp`, `segno`) are new runtime deps but are
  named in the X3 binding, so they are authorised like issue-32/33's deps.
- **TOTP secret encryption at rest** (X5/P-ADR-009) is deferred: the secret is written to the
  existing `owner_account.totp_secret` text column now; the shared Fernet helper arrives with
  S-014 (encrypted refresh token), and `create-owner` can be re-run to re-provision. No plaintext
  secret persists into production if S-014 lands before go-live.
- **TOTP replay suppression** ("a used code is refused again") needs a persisted last-code field
  the canonical model lacks; S-007 implements the ±1-window check only.
- **Locked-message timezone** defaults to `Europe/Amsterdam` (EX-WEB-14's example) until S-013
  persists `settings.business_timezone` and the api passes it.
- **Issuer label** for the otpauth URI is cosmetic and not specified; the CLI uses the portal
  name as issuer.
- `app.cli` and `app.main` are modules outside the layer list (composition roots), so
  `.importlinter` needs no change; `app.cli` imports only service/config/mapping.
- The 12-file estimate is exceeded for the same reason as issue-31: X3 forces the sessions table,
  the repository write path, and the web guard that the estimate under-counted.

Status chosen: ready.
