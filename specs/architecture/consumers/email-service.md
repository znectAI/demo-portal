# Transactional email service

Status: Active
Requirements: R-INT-8, R-INT-9, R-INT-10, R-INT-11, R-INT-12, R-INT-13, R-INT-14, R-SEC-1, R-SEC-3
Use cases: UC-001, UC-002, UC-003, UC-004
Pattern: P3 (outbound send via the outbox), P4 (inbound delivery/bounce webhook)

A transactional email service (for example Postmark or Amazon SES) sends the four kinds of email:
the confirmation, the reminder, the daily update and the owner alerts (R-INT-8, R-HEAD-9).

## Direction and format

Outbound only from the portal to the email service (R-INT-9). JSON API request with HTML and
plain-text bodies built from portal templates in English; times shown in the business's local
time; the confirmation email includes an `.ics` calendar attachment (R-INT-10).

## Transport

HTTPS API, sent through the outbox after the domain transaction commits (R-INT-11, R-CON-4). The
sender domain is verified with SPF, DKIM and DMARC so emails reach the inbox (R-INT-11). Delivery
and bounce status comes back through a webhook and is written to the email log (R-INT-9).

## Auth

An API key kept in the hosting secret store (Secret, R-SEC-1). Webhooks are verified by signature
or basic auth (R-INT-12).

## Access

A send-only key for one verified sender domain the business provides; recipients are customers and
the owner's notification email (R-INT-13).

## Observability (CR-2)

Each send logs under the trace id stored on its outbox row (P-ADR-007) and sends it with the
message as metadata `trace_id`; the delivery/bounce webhook reads it back and records it with the
`email_log` update, so a bounce links to the booking that caused it.

## Failure

Retries follow each use case: confirmation up to 24 hours, reminder every 2 minutes until the
appointment start, daily update 3 times within 1 hour. Hard bounces are marked Failed and not
retried. Each attempt is recorded in the email log (R-INT-14). A failed confirmation does not
affect the saved booking (UC-001). A missed daily update alerts the operator (R-AC-22).

## Mapping

```yaml
id: EX-EMAIL-1
mapping: to_confirmation_email
input:
  appointment:
    customer_email: "customer@example.com"
    start_time: "2026-12-01T14:00:00Z"
    reference: "APT-0001"
  timezone: "America/New_York"
  business_phone: "01234 567890"
output:
  to: "customer@example.com"
  subject: "Your appointment is confirmed"
  text_body: "Your appointment is on Tuesday 1 December at 09:00. Reference APT-0001."
  html_body: "<p>Your appointment is on Tuesday 1 December at <b>09:00</b>. Reference APT-0001.</p>"
  attachment:
    name: "appointment.ics"
    content_type: "text/calendar"
```