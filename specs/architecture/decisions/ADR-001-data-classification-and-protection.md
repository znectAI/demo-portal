# ADR-001 Data classification and protection

Status: Accepted
Requirements: R-SEC-1, R-SEC-3
Use cases: UC-001, UC-004

## Context

The portal handles customer personal data (name, email, optional phone, free-text note), owner
credentials, the Google OAuth token, and API keys. The platform standards define the architecture
but not how this data is classified and protected. The requirements classify the data and demand
a specific protection level, so the design needs one place that states it.

## Decision

- **Classification (R-SEC-1):**
  - *Confidential* — customer name, email, phone and note.
  - *Secret* — owner credentials (password hash, TOTP secret) and the Google OAuth refresh token,
    and the email-service API key.
  - *Internal* — settings and slot availability; *public* — free/busy (no customer details).
- **Protection (R-SEC-3):**
  - HTTPS only, TLS 1.2 or higher, with HSTS.
  - Database and backups encrypted at rest.
  - The Google OAuth refresh token, the TOTP secret and the email-service API key are held in the
    secret store and encrypted at rest when kept in the database.
  - Secrets never appear in logs or emails, apart from the customer's own details in their own
    emails.
- The booking form tells customers not to include health or other sensitive details in the note
  (R-SEC-1), and links to the privacy notice (R-SEC-2).

## Consequences

- The note field is treated as Confidential and redacted from application logs.
- Every layer that copies data (mapping, repository, integrations) must not log Secret or
  Confidential values; this is checked in review and by the log-masking rule in ADR-002.
- Data classes are visible in the canonical model (`x-requirements` cite R-SEC-1 on personal-data
  entities), so a reviewer can trace each field to its class.