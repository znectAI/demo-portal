# ADR-002 Privacy, logging and audit

Status: Accepted
Requirements: R-SEC-2, R-SEC-6
Use cases: UC-004

## Context

The portal processes personal data and must satisfy the privacy law of the business's own
country, which the requirements leave to be named. It also needs controlled logging and an audit
trail of owner actions. These are project decisions the platform standards do not make.

## Decision

- **Privacy (R-SEC-2):** the national privacy law of the business's country applies. Customer data
  is processed only to deliver the appointment, never for marketing. The booking form links to a
  privacy notice. Data-processing agreements are in place with the hosting provider, the email
  provider and Google. The owner handles access and deletion requests from the settings page by
  searching on email, within 30 days, or sooner if the national law requires it.
- **Logging and audit (R-SEC-6):** application logs mask the customer email and phone and are kept
  for 30 days. An audit trail of owner logins and settings changes is kept for 12 months (the
  `audit_log` table).
- Log and audit retention is enforced by scheduled deletion jobs that run against the retention
  periods in `persistence.yaml` (email log 90 days, audit log 12 months, application logs 30 days).

## Consequences

- Retention is operational code, not just documentation: the anonymisation of 12-month-old
  appointments (R-SRC-1) and the deletion of expired email-log and audit rows are scheduled jobs.
- The audit trail records `actor_email`, `event_type` (`login` or `settings_change`) and the
  old/new values in `detail`, so a settings change is attributable (R-SEC-6).
- Until the specific law is named (see the overview assumption), the 30-day subject-request
  deadline is the design's default and may tighten when the law is confirmed.