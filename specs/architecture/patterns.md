> Source: znectAI standards v3, library.yaml (patterns, python-fastapi). Do not edit here:
> amend it with a project ADR, or change the standard.

# Pattern catalogue — python-fastapi

Two kinds of pattern. A **use-case pattern** (P-n) is the shape of one use case: a use case
names the pattern(s) it follows and describes only what is specific to it. A **cross-cutting
pattern** (X-n) is what every use case runs inside (tracing, audit, login, retention,
configuration): use cases don't name them; the foundation stories build them once.

Participants are the layers from the project's `overview.md`; the same names are enforced by the
layering check. Mapping and errors follow P-ADR-006: mapping happens at the interface where the
representation changes (consumer ↔ api, repository ↔ database, integrations ↔ external system),
and each layer raises only its own errors. The notes under each diagram show the error path.

Each pattern is generic; the **binding** under it says how this stack builds it and names the
**reference implementation** to copy. A binding marked *draft* has none yet: the project's first
story that builds the pattern becomes the reference, and is promoted into the library.

The text between `<!-- library … -->` markers comes from the library: never edit it here.
Each pattern's `### … in this project` block is this project's own: its values, its
variations, its reference implementation once built, and any **Deviation** (citing the
project ADR that decides it). The render keeps those blocks.

---

<!-- library P1 begin -->
## P1 Query

Read canonical data and return it in a consumer's format. No writes, no transaction beyond a
read.

```mermaid
sequenceDiagram
  participant C as Consumer (web UI / API client)
  participant A as api
  participant S as service
  participant R as repository
  participant D as Postgres
  participant M as mapping
  C->>A: GET resource (consumer identifiers)
  A->>S: get(canonical identifiers)
  S->>R: load
  R->>D: SELECT
  D-->>R: rows
  R-->>S: canonical entity (derived fields computed)
  S-->>A: canonical entity
  A->>M: to_<consumer>(entity)
  M-->>A: consumer format
  A-->>C: 200 + body
  Note over R,S: no row → repository NotFound → service raises a domain NotFound
  Note over A,M: domain error → mapping error shape → api serializes 404 problem+json
```

**Binding (python-fastapi, proven, reference: reference-orders UC-002).** Reference implementation (reference-orders): **UC-002 View order** — `app/api/web_bff.py:get_order`,
`app/service/orders.py:get_order`, `app/mapping/web_ui.py:order_detail_view`.
<!-- library P1 end -->

### P1 in this project

Nothing specific to this project yet.

---

<!-- library P2 begin -->
## P2 Command

Change state under domain rules, in one transaction.

```mermaid
sequenceDiagram
  participant C as Consumer
  participant A as api
  participant M as mapping
  participant S as service
  participant R as repository
  participant D as Postgres
  C->>A: POST (consumer format)
  A->>M: to_canonical_command(request)
  M-->>A: canonical command
  A->>S: execute(command)
  S->>S: check invariants and rules
  S->>R: save (transaction begins)
  R->>D: INSERT / UPDATE (persisted subset only)
  R-->>S: saved entity (transaction commits)
  S-->>A: canonical result
  A->>M: to_<consumer>(result)
  A-->>C: 201 + body
  Note over S,A: rule violated → DomainError → 422 problem+json<br/>nothing is written
  Note over R,S: unique-key clash → repository Conflict → service raises a domain error (409 or 422)
  Note over A,M: the mapping names the failing field in the consumer's terms (fieldErrors / errors[])
```

**Binding (python-fastapi, proven, reference: reference-orders UC-001).** Reference implementation (reference-orders): **UC-001 Create order** — `app/api/web_bff.py:create_order`,
`app/mapping/web_ui.py:create_order_command`, `app/service/orders.py:create_order`.
<!-- library P2 end -->

### P2 in this project

Nothing specific to this project yet.

---

<!-- library P3 begin -->
## P3 Outbound integration

Send canonical data to an external system in its format. Never inside the domain
transaction; safe to repeat.

```mermaid
sequenceDiagram
  participant S as service
  participant I as integrations
  participant M as mapping
  participant X as External system
  participant R as repository
  S->>I: send(canonical entity)
  I->>M: to_partner(entity)
  M-->>I: partner payload
  I->>X: POST payload + Idempotency-Key (stable per entity)
  alt accepted
    X-->>I: 2xx + partner reference
    I-->>S: partner reference
    S->>R: record reference + status change (own transaction)
  else timeout / 5xx
    X-->>I: error
    I-->>S: TemporaryFailure (after bounded retries)
    S->>S: leave state unchanged; retry job picks it up later
  else 4xx
    X-->>I: rejected
    I-->>S: PermanentFailure
    S->>R: record failure for a human (no retry)
  end
```

**Binding (python-fastapi, proven, reference: reference-orders UC-004).** Reference implementation (reference-orders): **UC-004 Send order to warehouse** —
`app/service/fulfilment.py:send_to_warehouse`, `app/integrations/warehouse.py`,
`app/mapping/warehouse.py:outbound_order`.
<!-- library P3 end -->

### P3 in this project

Nothing specific to this project yet.

---

<!-- library P4 begin -->
## P4 Inbound integration

Accept a call from an external system, in its format, and apply it to canonical state.

```mermaid
sequenceDiagram
  participant X as External system
  participant A as api
  participant M as mapping
  participant S as service
  participant R as repository
  X->>A: POST event (partner format) + signature
  A->>A: verify signature (401 if invalid)
  A->>M: to_canonical(event)
  M-->>A: canonical event
  A->>S: apply(event)
  S->>S: check transition is allowed
  S->>R: save status change (transaction)
  S-->>A: applied | duplicate
  A-->>X: 200 (also for duplicates: idempotent)
  Note over S,A: transition not allowed → 409; unknown reference → 404
```

**Binding (python-fastapi, proven, reference: reference-orders UC-005).** Reference implementation (reference-orders): **UC-005 Receive shipment update** —
`app/api/warehouse_webhook.py`, `app/mapping/warehouse.py:inbound_event`,
`app/service/fulfilment.py:apply_shipment_event`.
<!-- library P4 end -->

### P4 in this project

Nothing specific to this project yet.

---

<!-- library P7 begin -->
## P7 Scheduled job

Do work at a time of day or on an interval, with no request behind it: send due reminders, poll
an external system, build a daily summary, apply retention. (P6, events between services, is
reserved and not defined yet.)

Rules:
- **One run at a time.** A run takes a lock for its job name before it starts; a second scheduler
  or a slow previous run makes it skip, never run twice.
- **Idempotent per period.** A run knows which period or items it covers ("the daily update for
  2026-12-01", "reminders due up to 09:05") and records what it finished, so a repeat does
  nothing new.
- **Catch-up.** After downtime the next run covers everything missed since the last recorded
  period, up to a stated limit; older work is logged and skipped, not silently dropped.
- **Each item has its own outcome.** One failing item doesn't stop the run; it is retried or
  marked failed by the rules of the use case, and the run logs counts (done, skipped, failed).
- **Traced.** Each run starts its own trace (X1); items that came from a request keep that
  request's trace when it was stored with them (the outbox, X1).
- **Time zones.** A "07:00" schedule is in the time zone the requirements name; the run computes
  its period in that zone and stores UTC.

```mermaid
sequenceDiagram
  participant T as scheduler
  participant J as jobs
  participant R as repository
  participant S as service
  T->>J: tick (job name, now)
  J->>R: take lock for job name
  alt lock held elsewhere
    R-->>J: busy
    J->>J: log "skipped: already running"
  else lock taken
    J->>R: last finished period
    J->>S: run(periods since last, up to the catch-up limit)
    loop each due item
      S->>S: do the work (P2 command, P3 send via the outbox)
      S->>R: record the item's outcome (own transaction)
    end
    J->>R: record the period finished, release the lock
    J->>J: log counts: done, skipped, failed
  end
```

**Binding (python-fastapi, draft).** Draft: no reference implementation yet. Jobs live in `app/jobs/<name>.py`, one function per job
taking `now`; APScheduler (or the platform's cron) calls them. The lock is a Postgres advisory
lock (`pg_try_advisory_lock(hashtext(job_name))`) taken through a repository function; finished
periods are rows in a `job_runs` table (`job`, `period`, `finished_at`, counts, `trace_id`).
Tests call the job function directly with a fixed `now`; no test waits for a scheduler.
<!-- library P7 end -->

### P7 in this project

- The jobs (overview, `jobs` component): send due reminders every minute (UC-002), poll Google
  busy times every 4 minutes and event status every 5 minutes (UC-005, UC-006), send the daily
  update at 07:00 in the business time zone (UC-003), retry due outbox rows, and the retention
  jobs (X4).
- One lightweight scheduler process beside the api (overview, deployment); times are computed in
  the business time zone and stored in UTC (R-SRC-6).

---

<!-- library X1 begin -->
## X1 Observability: trace id, logs, error references, health (P-ADR-007)

Cross-cutting: every use case runs inside it; the skeleton stories build it once.

- **Trace context.** The api accepts a valid W3C `traceparent` or starts a trace; the trace id
  lives in request-scoped context, never a function argument through the domain. Jobs start a
  trace per run (P7). The outbox stores `trace_id` with each row and the sender restores it, so
  a send and its retries log under the request that caused them. Outbound calls send
  `traceparent` (or the system's correlation field); inbound webhooks record the original trace
  id when the event carries it back.
- **Logs.** One JSON object per line: `time` (UTC), `level`, `trace_id`, `layer`, `event`,
  `message`, plus request fields (`route`, `status`, `ms`) or job fields (`job`, counts).
  Personal data is masked as the project's privacy decision says. `error` = a person must look;
  `warning` = handled failure; `info` = one line per request and per job run.
- **Error references.** Every error a user sees, other than a field message they can fix, shows
  the first 8 characters of the trace id. Unexpected errors are a 500 problem+json with only
  `traceId` (P-ADR-006).
- **Event tables.** Tables that record events (audit X2, outbox, email or message logs,
  inbound events) have a `trace_id` column.
- **Health.** `/health/live` (the process answers) and `/health/ready` (the database answers,
  the scheduler is running); no secrets or versions of dependencies in the response.
- **Alerts.** The project's monitoring requirement becomes rules over the logs and tables (error
  rate, outbox age, a missed scheduled run); each alert names the trace ids it counts.

```mermaid
sequenceDiagram
  participant W as web UI
  participant A as api
  participant S as service
  participant R as repository
  participant O as outbox sender
  participant X as external system
  W->>A: request (traceparent)
  A->>A: set trace context; log request line
  A->>S: command (no trace argument)
  S->>R: save entity + outbox row (trace_id)
  A-->>W: response (traceparent) or problem+json (traceId)
  O->>O: restore trace_id from the outbox row
  O->>X: send (traceparent)
  Note over A,X: every log line on this path carries the same trace_id
```

**Binding (python-fastapi, draft).** Draft: no reference implementation yet (the first project's skeleton story becomes it).

- **`app/observability.py`** (the only module the other layers import for this): a
  `contextvars.ContextVar` holding the current trace id; `current_trace_id()`;
  `new_trace()` for jobs; a `logging.Formatter` that writes one JSON object per line with
  `time`, `level`, `trace_id`, `layer`, `event`, `message`, and masks personal data as the
  project's privacy ADR says.
- **api**: a middleware in `app/main.py` that reads a valid `traceparent` (else starts a trace),
  sets the context variable, writes one `info` line per request (method, route, status, ms), and
  returns `traceparent`. The exception handler's 500 problem+json carries only `traceId`.
- **web UI**: the BFF client creates a `traceparent` per call and sends it; an error view model
  shows the first 8 characters as the reference the user can quote.
- **repository**: tables that record events (audit, outbox, email or message log, inbound
  events) have a `trace_id` column filled from the context variable at insert.
- **outbox / jobs**: the outbox row keeps `trace_id`; the sending job restores it before the
  send, so the send and every retry log under the original request. A scheduled run starts its
  own trace with `new_trace()`.
- **integrations**: an `httpx` event hook adds `traceparent` (or the system's correlation field)
  to every outbound request and logs the response status and time under the trace.
- **health**: `app/api/health.py` with `/health/live` and `/health/ready` (a `SELECT 1` and the
  scheduler's last heartbeat).
<!-- library X1 end -->

### X1 in this project

- Logs mask customer email and phone and are kept for 30 days (R-SEC-6, ADR-002).
- How the trace crosses each interface: the overview's `## Observability` section; NFR-10.

---

<!-- library X2 begin -->
## X2 Audit trail

Cross-cutting: a record of who did what, when, for the actions the requirements say must be
attributable (logins, settings changes, data access or deletion).

Rules:
- **Same transaction as the change.** The audit row is written by the service in the
  transaction that makes the change; if the change rolls back, so does its audit row. A change
  with no audit row can't exist.
- **Append-only.** No update or delete except the retention job (X4); the application's database
  role may not update the table.
- **What a row holds.** `occurred_at` (UTC), the actor (account id or email), `event_type` from a
  fixed list in the model, `detail` (what changed: old and new values for settings; counts for
  bulk actions), `trace_id` (X1).
- **Minimal personal data.** A row about personal data records the action and how many records,
  not the data itself; a deletion's audit row never keeps what was deleted. Secrets never.
- **Retention** comes from the table's `retention` in `persistence.yaml` and is applied by X4.
- **Reading it** is an owner/admin action and is itself not audited unless the requirements say
  so.

```mermaid
sequenceDiagram
  participant A as api
  participant S as service
  participant R as repository
  participant D as database
  A->>S: change settings (actor from the session)
  S->>R: begin transaction
  S->>R: update settings
  S->>R: insert audit row (actor, event_type, old/new, trace_id)
  R->>D: COMMIT (both or neither)
```

**Binding (python-fastapi, draft).** Draft: no reference implementation yet. `app/repository/audit.py:record(conn, actor, event_type,
detail)` takes the service's open transaction and fills `occurred_at` and `trace_id` itself;
`event_type` is the canonical model's enum. A migration grants the application role `INSERT`
and `SELECT` on the audit table only (no `UPDATE`); the retention job runs as the migration role.
<!-- library X2 end -->

### X2 in this project

- Audited: every owner login (success or failure) and every settings change, with old and new
  values; kept 12 months (R-SEC-6, R-SRC-2, ADR-002). Table `audit_log`; privacy requests
  (UC-007) are audited too (`privacy_*` event types), without the customer's email.

---

<!-- library X3 begin -->
## X3 Authentication and sessions (P-ADR-009)

Cross-cutting: how people with accounts log in and stay logged in. Anonymous use (a public
booking page) needs none of it.

- **Accounts.** Password hashed with Argon2id (P-ADR-009's parameters); the plaintext is never
  stored or logged. Minimum length from the requirements (default 12).
- **Second factor.** TOTP for admin roles: the secret is stored encrypted; enrolment shows a QR
  code once and is confirmed by one valid code; codes are checked with a ±1 step window and a
  used code is refused again.
- **First account.** Created by a command run by whoever deploys (email, password, role), never
  by a public sign-up page; it refuses to create a second admin unless told to.
- **Login.** One message for any wrong email, password or code (never which part); failed
  attempts counted per account; lockout after the requirement's limit (default 5) for its
  period (default 15 minutes), shown with when it ends. Every login, success or failure, is
  audited (X2) without the password.
- **Sessions.** Server-side session rows; the browser holds only an opaque id in a cookie
  (`HttpOnly`, `Secure`, `SameSite=Lax`); idle expiry from the requirements (default 8 hours)
  and an absolute limit (default 7 days); logout and a password change end the session(s).
  State-changing requests carry a CSRF token tied to the session.
- **Authorisation.** Checked in the api layer only, from the session's role, before the service
  is called; the service trusts its caller and never reads cookies. A missing session is 401
  (the UI goes to login, keeping where the user was going); a wrong role is 403.

```mermaid
sequenceDiagram
  participant W as web UI
  participant A as api
  participant S as service (auth)
  participant R as repository
  W->>A: POST /login (email, password, code)
  A->>S: login(email, password, code)
  S->>R: load account, failed count, lock
  alt locked
    S-->>A: Locked(until)
  else wrong password or code
    S->>R: count failure (lock at the limit); audit
    S-->>A: InvalidCredentials
  else ok
    S->>R: reset count; create session; audit
    S-->>A: session id, CSRF token
  end
  A-->>W: Set-Cookie session (HttpOnly, Secure, SameSite) or one error message
```

**Binding (python-fastapi, draft).** Draft: no reference implementation yet. `argon2-cffi` for hashing (P-ADR-009's parameters),
`pyotp` for TOTP, `segno` for the enrolment QR code. Sessions in a `sessions` table (opaque id =
`secrets.token_urlsafe(32)`, stored as its SHA-256). A FastAPI dependency
`app/api/auth.py:require_role(role)` reads the cookie, loads the session, checks idle and absolute
expiry and the CSRF header on unsafe methods. The first account: `python -m app.cli create-owner
--email ...` (prompts for the password; prints the QR code once).
<!-- library X3 end -->

### X3 in this project

- One role: the owner (R-ROLE-1); customers have no accounts.
- Password of at least 12 characters plus a TOTP code; lock for 15 minutes after 5 failed
  attempts; session expires after 8 hours of inactivity (R-SEC-4) — the P-ADR-009 defaults.
- The first account: the `create-owner` command (UC-004.AC5).

---

<!-- library X4 begin -->
## X4 Retention and erasure

Cross-cutting: keep personal and operational data only as long as the requirements say, and
remove a person's data when they ask.

- **Rules live in the design.** Each table in `persistence.yaml` states its `retention`
  ("deleted after 90 days", "anonymised 12 months after the appointment"). Nothing else decides
  how long data is kept.
- **Retention jobs** (P7): one job per rule, daily, idempotent; it deletes or anonymises rows past
  their date in batches and logs counts. Application logs follow the logging platform's own
  retention setting, stated in the design.
- **Anonymise or delete.** Anonymise (overwrite personal fields with a fixed marker, keep ids,
  times and status) where counts or history must stay correct; delete where nothing depends on
  the row. The model says which per table.
- **Subject requests** (when the requirements have them): search by the person's identifier
  (usually email, case-insensitive) across every table that holds it; export everything found as
  a file; erase = the same anonymise/delete rules applied now, refused while the person has
  something in progress the requirements protect (an upcoming booking, an open order). Each
  search, export and erasure is audited (X2) without the person's identifier.
- **Copies outside the database** (an external calendar, the email provider, backups) are listed
  in the design with who removes them and when; backups age out on their own retention.

```mermaid
sequenceDiagram
  participant J as retention job (P7)
  participant R as repository
  participant D as database
  J->>R: rows past retention for table T (batch)
  R->>D: UPDATE personal fields to marker / DELETE
  R-->>J: count
  J->>J: log counts per table (trace per run)
```

**Binding (python-fastapi, draft).** Draft: no reference implementation yet. One P7 job, `app/jobs/retention.py`, runs every rule
from a table in `app/repository/retention.py` that mirrors `persistence.yaml`'s `retention`
lines (a test asserts the two agree). Anonymisation writes a fixed marker (`"[removed]"`) to
text fields and `NULL` to optional ones. Subject requests: `app/service/privacy.py` (search,
export as CSV, erase) behind an admin-only BFF route.
<!-- library X4 end -->

### X4 in this project

- Appointments: name, email, phone and note anonymised 12 months after the appointment date;
  reference, times and status kept (R-SRC-1). Email log deleted after 90 days (R-SRC-3). Audit
  log kept 12 months (R-SEC-6). The Google refresh token is deleted at once on disconnect
  (R-SRC-5). Rules per table: `persistence.yaml`.
- Subject requests: UC-007 (search by email, export, erase), owner only.

---

<!-- library X5 begin -->
## X5 Configuration and secrets

Cross-cutting: every setting the system needs, and every secret, in one place per environment.

- **One settings object**, typed, loaded once at start-up from the environment; the process
  refuses to start, naming the missing or invalid setting (never its value), when one is wrong.
  Other modules receive the values they need; they don't read the environment themselves.
- **Secrets** (API keys, OAuth client secrets, database password, encryption keys, signing
  secrets) come only from the environment's secret store, are never committed, never logged,
  never in error messages or health responses, and are masked when settings are printed.
- **Data encrypted in the database** (OAuth refresh tokens, TOTP secrets) uses a key from the
  secret store; the key's rotation is a documented operation.
- **Per environment**: local, CI, staging and production differ only in configuration; local and
  CI use fakes for external systems unless a test says otherwise. A `.env.example` lists every
  setting with a safe placeholder.
- **Business settings** the owner changes at runtime (slot length, contact details) are data in
  the database, not configuration.

**Binding (python-fastapi, draft).** Draft: no reference implementation yet. `app/config.py`: one `pydantic-settings` `Settings`
class (secrets as `SecretStr`), built once in `app/main.py` and passed to what needs it; a
failed validation exits with the setting's name. `.env.example` at the repo root. Encrypted
columns use `cryptography`'s Fernet with the key from the secret store.
<!-- library X5 end -->

### X5 in this project

Nothing specific to this project yet.
