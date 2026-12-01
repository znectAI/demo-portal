# ADR-003 Deployment, stack and hosting

Status: Accepted
Requirements: R-CON-1, R-CON-2, R-CON-3, R-CON-4, R-CON-5
Use cases: UC-001, UC-004

## Context

The requirements fix the stack, the calendar, the hosting, and the integration discipline. Most of
this follows the platform defaults; the hosting location and domain are project decisions the
platform standards do not make.

## Decision

- **Stack (R-CON-1):** Python/FastAPI, Postgres, and a React + TypeScript web UI with a
  backend-for-frontend — the platform default (P-ADR-005, P-ADR-003), adopted as-is.
- **Calendar (R-CON-2):** only the owner's existing Google Calendar; no other calendar product is
  supported.
- **Hosting (R-CON-3):** a managed cloud platform with managed Postgres, in a data-centre region
  inside the business's own country. znectAI operates it; the business pays, estimated under
  50 USD/month at target volume (re-checked if the country has limited cloud regions).
- **Integration discipline (R-CON-4):** integrations are called only through the outbox after the
  domain transaction commits (P-ADR-004); each layer maps data at its interface and has its own
  error types (P-ADR-006); Google errors are never shown raw to customers.
- **Domain (R-CON-5):** the portal runs on the business's own domain or subdomain (for example
  `book.<business>.com`), which the business provides; email is sent from the same domain.

## Consequences

- No platform decision is amended: the stack and layering are adopted unchanged, so no `Amends`
  line is needed.
- Hosting region is fixed by the business's country and is a constraint on the provider choice.
- The sender domain drives the SPF/DKIM/DMARC verification and the single verified sender domain
  for the email service (R-INT-11, R-INT-13).