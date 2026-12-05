Status: ready

Use case: none
Criteria: none
Pattern: P3, P4
Spec impact: none

## Summary
Add the email-service client as an outbox sender (`integrations/email_service.py`, channel
`email`), the `to_confirmation_email` mapping (EX-EMAIL-1) with an `.ics` attachment, the
`email_log` write on every send (Sent/Failed, attempts, trace_id), and the inbound
delivery/bounce webhook (P4) that verifies an HMAC signature and records the original trace_id.
Retry policy per email kind is set where the use cases enqueue (S-010/S-017/S-018); this story
builds the mechanism only.

## Interfaces

Config (`app/config.py`, X5) — three **optional** fields, so `Settings(database_url=...)` stays
valid for S-001's tests: `email_api_base_url: str = ""`, `email_api_key: SecretStr =
SecretStr("")`, `email_webhook_signing_secret: SecretStr = SecretStr("")`. `.env.example` gains
the three safe placeholders.

Mapping (`app/mapping/email_service.py`, imports `app.canonical` + stdlib `zoneinfo` only):
- `@dataclass(frozen=True) Attachment`: `name` ("appointment.ics"), `content_type`
  ("text/calendar"), `content` (VCALENDAR text).
- `@dataclass(frozen=True) ConfirmationEmail`: `to`, `subject`, `text_body`, `html_body`,
  `attachment`.
- `to_confirmation_email(*, appointment, timezone, business_phone) -> ConfirmationEmail` —
  EX-EMAIL-1: subject "Your appointment is confirmed"; text/HTML body "...<weekday> <day> <month>
  at <HH:MM>. Reference <ref>." (`%A %-d %B` / `%H:%M` in the business timezone, time in `<b>` for
  HTML); `.ics` VEVENT with `UID`=reference, `DTSTART`/`DTEND`=UTC `%Y%m%dT%H%M%SZ`,
  `SUMMARY:Appointment`, `DESCRIPTION` = reference + "To change or cancel, call <phone>.".
- `class EmailDeliveryStatus(StrEnum)`: `DELIVERED="delivered"`, `BOUNCED="bounced"`.
- `@dataclass(frozen=True) EmailDeliveryEvent`: `trace_id: str`, `status: EmailDeliveryStatus`,
  `recipient: str | None = None`, `occurred_at: datetime | None = None`; built by
  `email_event_from_json(data)` from `{"trace_id","type","recipient","occurred_at"}` (missing
  `trace_id`/unknown `type` → `ValueError` → api 422).

Email-channel outbox payload (what S-010 enqueues; the sender consumes):
`{"type", "appointment_reference"|null, "recipient", "scheduled_time" (ISO-8601 UTC),
"email": {…to_confirmation_email output…}}`.

Repository (`app/repository/email_log.py`, only this layer imports SQLAlchemy):
- `record_sent(database_url, *, type: EmailLogType, appointment_reference: str | None, recipient:
  str, scheduled_time: datetime, trace_id: str, now: datetime) -> EmailLog`, and the parallel
  `record_failed(...) -> EmailLog`. Insert-or-update keyed `(type, appointment_reference,
  scheduled_time)`: existing → `attempts`+1; new → `attempts`=1. `record_sent` sets
  `status=Sent`/`sent_time=now`; `record_failed` sets `status=Failed` (leaving `sent_time`). Both
  set `trace_id`.
- `find_by_trace_id(database_url, trace_id) -> list[EmailLog]`
- `mark_bounced(database_url, email_log_id) -> None` — sets `status=Failed` (hard bounce).

Sender (`app/integrations/email_service.py`, httpx P3): `EMAIL_CHANNEL = "email"`;
`class EmailServiceSender: __init__(self, *, api_key: str, base_url: str,
client: httpx.Client | None = None)` (client injected for `httpx.MockTransport` tests).
`send(self, *, payload, idempotency_key, trace_id) -> None`: `POST {base_url}/email` with
`Authorization: Bearer <key>`, `Idempotency-Key`, `X-Trace-Id: <trace_id>`, body `payload["email"]`.
2xx → `record_sent(...)` then `None`; 4xx → `record_failed(...)` + `PermanentFailure`;
timeout/5xx/connection → `record_failed(...)` + `TemporaryFailure`; payload missing its envelope
fields → `PermanentFailure`.

Webhook (`app/api/email_webhook.py` + `app/service/email.py`):
- `create_email_webhook_router(settings) -> APIRouter` exposes `POST /email/webhook`. Verifies
  `X-Email-Signature` == `hmac.compare_digest(hex(HMAC-SHA256(raw body, signing secret)))`;
  invalid/missing → `401` problem+json. Valid → `email_event_from_json` → `apply_delivery_event`.
- `service.email.apply_delivery_event(database_url, event: EmailDeliveryEvent) -> str` returns
  `"applied"|"duplicate"|"unknown"`: find email_log by `event.trace_id` (prefer the row whose
  `recipient` matches); `BOUNCED` → `mark_bounced` (`duplicate` if already `Failed`); `DELIVERED`
  → no change; no rows → `"unknown"`.
- API: `"unknown"` → `404`; malformed event → `422`; else `200 {"status":"ok"}` (idempotent). The
  handler logs under the **original** `event.trace_id`.

Wiring (`app/main.py`): in `create_app`, add `include_router(create_email_webhook_router(r))` and
`register_sender(EMAIL_CHANNEL, EmailServiceSender(api_key=r.email_api_key.get_secret_value(),
base_url=r.email_api_base_url))`.

## Files to change
- `app/mapping/email_service.py` — `Attachment`, `ConfirmationEmail`, `to_confirmation_email`, `EmailDeliveryStatus`, `EmailDeliveryEvent`, `email_event_from_json`
- `app/repository/email_log.py` — `record_sent`, `record_failed`, `find_by_trace_id`, `mark_bounced`
- `app/config.py` — three optional email/secret settings; `.env.example` — their safe placeholders
- `app/integrations/email_service.py` — `EmailServiceSender` + `EMAIL_CHANNEL`
- `app/service/email.py` — `apply_delivery_event`
- `app/api/email_webhook.py` — `create_email_webhook_router` (signature verify + route)
- `app/main.py` — register the email sender and the webhook router

## Size
Files: 12
Diff lines: ~480

## Steps
```yaml
- id: S1
  title: Confirmation mapping (EX-EMAIL-1) and .ics
  depends_on: []
  files: [app/mapping/email_service.py]
  done_when: to_confirmation_email returns the exact subject/text/html and an .ics whose VEVENT
    carries the reference and UTC DTSTART/DTEND; email_event_from_json accepts a valid body.
- id: S2
  title: Email-log repository
  depends_on: []
  files: [app/repository/email_log.py]
  done_when: record_sent/record_failed insert then upsert (attempts increments, key
    type+reference+scheduled_time), find_by_trace_id matches, mark_bounced sets Failed — against
    the migrated Postgres.
- id: S3
  title: Email sender (httpx) and configuration
  depends_on: [S2]
  files: [app/integrations/email_service.py, app/config.py, .env.example]
  done_when: EmailServiceSender POSTs to {base_url}/email with Bearer, Idempotency-Key and
    X-Trace-Id, writes email_log Sent/Failed, and raises Temporary vs Permanent as specified —
    verified through an injected httpx.MockTransport.
- id: S4
  title: Delivery/bounce webhook and wiring
  depends_on: [S1, S3]
  files: [app/service/email.py, app/api/email_webhook.py, app/main.py]
  done_when: POST /email/webhook rejects a bad signature (401), maps a valid event, marks a bounce
    Failed / leaves a delivery unchanged, returns 404 for an unknown trace_id, and create_app
    registers the router and sender.
```

## Acceptance criteria
1. **EX-EMAIL-1** — `to_confirmation_email` returns the documented `to`/`subject`/`text_body`/
   `html_body`/`attachment`, start time rendered in the business timezone.
2. **R-INT-10** — the `.ics` attachment is `text/calendar`; its VEVENT carries the reference and
   UTC start/end (DST-correct).
3. **P3** — the sender POSTs under the API key, a stable `Idempotency-Key` and the row's
   `X-Trace-Id`; 2xx → `None`, timeout/5xx → `TemporaryFailure`, 4xx → `PermanentFailure`.
4. **R-INT-14** — every attempt is recorded: failure → `Failed`, success → `Sent`, `attempts`
   increments per attempt, `trace_id` set, one row per email.
5. **R-INT-12 / P4** — `401` for a missing/invalid signature; a bounce marks the email_log row
   `Failed`, a delivery leaves it, and the original `trace_id` is recorded.
6. **P-ADR-007** — unknown trace_id → `404`, duplicate → `200` (idempotent); the webhook's log
   line records the original trace id under a fresh request trace.
7. **Tooling** — `ruff`, `ruff format --check`, `lint-imports`, `spec_check`, `pytest` pass; only
   `app.repository` imports SQLAlchemy and only `app.integrations` imports httpx.

## Test plan
- AC1 — `test_email_mapping.py::test_confirmation_email_matches_ex_email_1` (`EX-EMAIL-1`),
  plus local-time rendering (`R-INT-10`).
- AC2 — `test_email_mapping.py::test_ics_attachment_content_and_utc_times` (`R-INT-10`).
- AC3 — `test_email_service.py::{test_send_success,test_retryable_failure,test_permanent_failure,
  test_send_headers_and_body}` (`P3`), via `httpx.MockTransport`.
- AC4 — `test_email_log_repository.py::{test_record_upserts_attempts,
  test_record_sent_and_failed_status}`; `test_email_service.py::test_attempt_is_logged`
  (`R-INT-14`).
- AC5 — `test_email_webhook.py::{test_invalid_signature_401,test_bounce_marks_failed,
  test_delivery_leaves_sent}` (`R-INT-12`).
- AC6 — `test_email_webhook.py::{test_unknown_trace_id_404,test_duplicate_event_200,
  test_original_trace_id_logged}` (`P-ADR-007` / `P4`).
- AC7 — exercised by CI (`ruff`, `lint-imports`, `spec_check`, `pytest -q`).

## Risks and assumptions
- **Abstract provider** ("for example Postmark or SES"): the client targets this plan's wire
  contract (`POST {base_url}/email`, Bearer, `Idempotency-Key`, `X-Trace-Id`), faked at the HTTP
  boundary; a real provider's endpoint/headers are deployment-config, not a spec change.
- **Signature scheme**: R-INT-12 offers "signature or basic auth" and the story says "signature",
  so I fixed HMAC-SHA256 over the raw body (`X-Email-Signature`); a provider-specific scheme
  changes only `_verify_signature` and the secret.
- **email_log has no `Pending` state or correlation column**: the row is created on first attempt
  and updated on retries, keyed `(type, appointment_reference, scheduled_time)`; non-appointment
  kinds (S-017/S-018) reuse it with a NULL reference — if insufficient, the fix is a spec change.
- **Trace id is not unique across emails** (a booking also enqueues Google), so the webhook
  disambiguates by `trace_id` + `recipient`; finalised when S-010 wires the envelope.
- **`.ics` uses UTC DTSTART/DTEND** (DST-correct in any client); email *bodies* show business-local
  time (`R-INT-10`). **No spec/`.importlinter` change**: `EX-EMAIL-1` exists and all new modules
  sit inside existing layers.

Status chosen: ready.