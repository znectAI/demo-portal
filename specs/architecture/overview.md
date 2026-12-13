# Architecture overview — Demo portal (Appointment booking)

Requirements: R-CON-1, R-CON-2, R-CON-3, R-CON-4, R-CON-5, R-NFR-1, R-NFR-2, R-NFR-3, R-NFR-4, R-NFR-5, R-NFR-6, R-NFR-7, R-SEC-1, R-SEC-2, R-SEC-3, R-SEC-4, R-SEC-5, R-SEC-6

The portal lets a business's customers book a single type of appointment themselves, instead of
phoning the owner (R-GOAL-2). The owner's Google Calendar is the source of his availability: the
portal offers only the free slots there, and writes every booking back to it as an event
(R-HEAD-6, R-HEAD-8). A transactional email service sends the confirmation, reminder and daily
update emails.

## Platform decisions followed

- **P-ADR-001** — specs in the repo are the source of truth.
- **P-ADR-002** — one canonical model as JSON Schema in YAML; money in minor units (no money is
  in scope, R-DATA-5).
- **P-ADR-003** — the web UI gets view models from a backend-for-frontend (`/ui/api`).
- **P-ADR-004** — outbound integrations go through an outbox, outside the domain transaction.
- **P-ADR-005** — the default stack: Python 3.12 / FastAPI, Postgres 16, React + TypeScript.
- **P-ADR-006** — layer boundaries: mapping at each interface, errors per layer.
- **P-ADR-007** — one trace id from the screen to the database and every integration; JSON
  logs; every error the user sees carries a reference (adopted in CR-2).
- **P-ADR-008** — the screens are designed in `screens.md` and reviewed by the owner (adopted
  in CR-2).
- **P-ADR-009** — authentication defaults: server-side sessions, Argon2id, TOTP for the owner
  (adopted with standards v3; R-SEC-4 sets the same numbers).

The standards followed, with the reason for each, are in `standards.yaml`; each pattern's
project-specific part is its "in this project" block in `patterns.md`.

Project decisions the platform leaves open, and the security/compliance decisions that are not an
integration's auth, are recorded as ADRs: **ADR-001** (data classification and protection),
**ADR-002** (privacy, logging and audit), **ADR-003** (deployment, stack and hosting).

## Layers and components

The layers of P-ADR-005 / P-ADR-006, and the external systems:

- **api** (FastAPI, the composition root): the web BFF (`/ui/api`) for the portal and settings
  pages, and the email-service webhook endpoint.
- **service** (domain): availability/slot computation, the booking command, the reminder and
  daily-update jobs, the calendar sync, cancellation detection and affected-appointment flagging,
  the owner login and settings.
- **repository** (SQLAlchemy Core + psycopg): row ↔ canonical mapping against Postgres.
- **integrations** (httpx): the Google Calendar client and the email-service client.
- **mapping**: view models for the web UI, the Google Calendar and email formats, the webhook
  inbound format.
- **jobs** (scheduler): poll busy times every 4 minutes and event status every 5 minutes, send
  reminders every minute, send the daily update at 07:00 local, and retry due outbox rows.

```mermaid
flowchart LR
    subgraph Consumers
        WebUI[web UI<br/>portal + settings]
    end
    subgraph Backend
        BFF[api / BFF<br/>FastAPI]
        SVC[service]
        REPO[repository]
        MAP[mapping]
        INT[int<br/>httpx]
        JOB[jobs / scheduler]
        DB[(Postgres 16)]
    end
    subgraph External
        GCal[Google Calendar API v3]
        Mail[Transactional email service]
    end
    WebUI -- HTTP /ui/api --> BFF
    BFF --> MAP --> SVC --> REPO --> DB
    SVC --> MAP
    INT --> MAP
    SVC -- outbox (after commit) --> INT
    JOB --> SVC
    INT --> GCal
    INT --> Mail
    Mail -- delivery/bounce webhook --> BFF
```

The web UI talks only to its BFF over HTTP (P-ADR-003). Outbound calls to Google Calendar and the
email service are made by `integrations` via the outbox after the domain transaction commits
(P-ADR-004, R-CON-4). Two Google Calendar reads are *synchronous queries* rather than outbox
writes: the free/busy re-check at Confirm (3-second timeout) and the busy-time read for slot
filtering — both are reads for availability, not side-effecting sends.

## Non-functional requirements

| NFR | Requirement | Target | How it is verified | Requirements |
|---|---|---|---|---|
| NFR-1 | Portal availability | 99.5% per month (about 3.6 h of downtime); planned maintenance 22:00–06:00 local | uptime probe every 1 minute, tracked against the SLO | R-NFR-1 |
| NFR-2 | Response time, 95th percentile | slot list under 1.5 s; Confirm under 2 s including the Google free/busy re-check; settings pages under 1 s | load test in staging before go-live (R-TEST-2) | R-NFR-2 |
| NFR-3 | Capacity | 100 concurrent visitors and 200 bookings per day without slowing down | load test in staging against 100 concurrent visitors (R-TEST-2) | R-NFR-3 |
| NFR-4 | Timeliness | confirmation email within 1 min; Google event within 5 min; reminder within 2 min of due; deletion detected within 15 min; daily update by 07:15 local | monitored through outbox age and job logs (NFR-7) | R-NFR-4 |
| NFR-5 | Backup and recovery | daily backup plus point-in-time recovery; RPO 1 h; RTO 8 h; backups kept 30 days | restore drill in staging | R-NFR-5 |
| NFR-6 | Usability | viewports 360 px and up; last 2 versions of Chrome, Safari, Edge and Firefox; WCAG 2.1 AA; English only | responsive and accessibility checks in CI | R-NFR-6 |
| NFR-7 | Monitoring and alerting | uptime checked every 1 min; alert on error rate above 5% over 5 min, outbox jobs older than 1 h, or a missed daily update | alert rules in the ops dashboard | R-NFR-7 |
| NFR-8 | Owner authentication | password 12+ characters plus a TOTP one-time code; 15-minute lockout after 5 failed attempts; 8-hour session | automated tests (R-TEST-2) and staging E2E | R-SEC-4 |
| NFR-9 | Anti-abuse on the public portal | at most 10 booking attempts per IP per hour; CAPTCHA on Confirm; at most 2 upcoming appointments per email | automated tests (R-TEST-2) and staging E2E | R-SEC-5 |
| NFR-10 | Traceable requests (CR-2, P-ADR-007) | 100% of requests, outbox sends, webhook events and job runs log JSON lines with their trace id; every error other than a field message shows the 8-character reference | automated tests in the skeleton and outbox stories, and a staging check that one booking's trace id finds its request, outbox send and email | R-SEC-6, R-NFR-7 |

## Observability

Added by CR-2 (P-ADR-007). One trace id follows each request; one search by it shows the whole
path, including outbox sends that happen later.

| Interface | How the trace id travels |
|---|---|
| web UI → api (`consumers/web-ui`) | the BFF client sends `traceparent` on every `/ui/api` call; the api returns it, and every error view model carries `reference` (the first 8 characters), shown with the message (EX-WEB-8..11, 14, 21) |
| api → service → repository | a context variable; never a function argument |
| database | `email_log.trace_id`, `audit_log.trace_id` and the outbox row's `trace_id` are filled from it at insert |
| outbox → Google Calendar (`consumers/google-calendar`) | the outbox row's `trace_id` is restored before each send and retry; the request, its status and time are logged under it (Google takes no correlation header) |
| outbox → email service (`consumers/email-service`) | restored the same way, and sent with the message as metadata `trace_id`, so the delivery/bounce webhook carries it back |
| email service → api (webhook) | a new trace per event; the log line and the `email_log` update record the original `trace_id` from the event's metadata |
| jobs (busy-time poll, reminders, daily update, retention, outbox retry) | each run starts its own trace; each item it handles logs under the run's trace, or the outbox row's |

**Logs.** One JSON object per line: `time`, `level`, `trace_id`, `layer`, `event`, `message`, plus
`route`, `status` and `ms` for requests and `job` for jobs. Customer email and phone are masked
and notes are never logged (ADR-002); logs are kept 30 days (R-SEC-6).

**Errors.** P-ADR-006 per layer; the api's unexpected errors are a 500 problem+json with only
`traceId`, shown to the user as EX-WEB-21. Field messages (EX-WEB-6) carry no reference.

**Alerts.** NFR-7's rules; each alert email names the trace ids of the failures it counts.

## Assumptions

- **R-CON-3** — the design assumes a managed cloud platform with managed Postgres in a data
  centre inside the business's country, costing under 50 USD/month at target volume. If no such
  region exists the estimate is re-checked (already flagged in the requirement).
- **Architect's assumption — slot grid for non-30-minute slots**: R-RULE-2 says slots "start on
  the hour and half hour" and lets the owner choose 15, 30, 45 or 60 minutes. The 15, 30 and 60
  minute lengths divide the half-hour grid evenly; a 45-minute slot starts on the hour or half
  hour and leaves a 15-minute remainder. If the business wants 45-minute slots to pack tightly,
  slot starts must be allowed on the quarter hour instead.
- **Architect's assumption — CAPTCHA provider**: R-SEC-5 says "an invisible CAPTCHA (for example
  Cloudflare Turnstile)". I assume Cloudflare Turnstile. If another provider is used, the
  verification wiring in the web BFF changes.
- **Architect's assumption — the privacy law to name**: R-SEC-2 leaves "the specific law still
  needs to be named". The design applies the business's own national privacy law, with a
  30-day deadline for access/deletion requests unless that law is stricter. ADR-002 is written
  against this assumption.
- **Architect's assumption — busy-time cache**: R-SRC-4 allows the busy-time cache to be "memory
  or a cache table". The api and the scheduler are separate processes with no shared memory, so
  the cache is a Postgres cache table (`busy_cache`) holding only each busy span's start and end
  instants plus a freshness stamp. The busy-time poll runs every 4 minutes (its interval plus the
  scheduler's poll delay is shorter than the freshness window, so a fresh entry is always present
  before the previous one ages out), replaces the table wholesale, and the slot list and Confirm
  read it with the same 5-minute freshness rule (ADR-004).
- **Architect's assumption — who the "operator" is**: R-NFR-7 alerts "the operator"; R-INT-13
  makes the owner's notification email the recipient of owner alerts. I assume operational alerts
  go to the owner's notification email. If a separate operator exists, alert routing changes.
- **Architect's assumption — single scheduler process**: the reminder (1 min), daily update
  (07:00), calendar polling (5 min) and outbox retry jobs run in one lightweight background
  worker process. If volume grows, they move to a dedicated scheduler without changing the specs.
- **Architect's assumption — the flag is never auto-cleared**: UC-005.AC5 (C-4) says a Booked
  appointment whose time was blocked is flagged to the owner, but not what clears the flag. I
  assume `flagged` stays true until the owner resolves it — by deleting the event in Google
  Calendar (which UC-006 turns into a Cancellation) or after the appointment has taken place. If
  the owner instead wants a block removed to un-flag automatically, the busy-time read would also
  clear the flag when the overlap disappears.