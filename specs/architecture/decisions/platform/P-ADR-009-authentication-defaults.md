> Source: znectAI standards v3, decisions/P-ADR-009-authentication-defaults.md. Do not edit here:
> amend it with a project ADR, or change the standard.

# P-ADR-009 Authentication defaults: server-side sessions, Argon2id, TOTP for admin roles
Status: Accepted · 2026-12-02 · decided by Ravi (architect)

## Context
demo-portal's owner login (password, authenticator code, lockout, 8-hour session) was being
designed from scratch, and no story created the first account. Every client system with staff or
owner accounts needs the same choices, and getting them wrong is a security defect, not a style
question.

## Decision
1. **Sessions are server-side.** The browser holds only an opaque session id in a cookie
   (`HttpOnly`, `Secure`, `SameSite=Lax`); the session row holds the account, role, created and
   last-seen times. No tokens the browser can read (no JWT in local storage). State-changing
   requests carry a CSRF token tied to the session.
2. **Passwords are hashed with Argon2id** (memory 64 MiB, time cost 3, parallelism 1, or the
   library's current recommendation if stronger). Minimum length 12 unless the requirements say
   more. Plaintext is never stored, logged or emailed.
3. **Admin roles use TOTP** as a second factor (RFC 6238, 30-second step, ±1 step); the secret
   is encrypted at rest (X5). Customer or end-user accounts, if a project has them, follow the
   project's requirements.
4. **Lockout and expiry defaults**: 5 failed attempts lock the account for 15 minutes; idle
   expiry 8 hours; absolute session limit 7 days. A project's requirements override the numbers.
5. **The first admin account is created by a command** run by whoever deploys, never by a public
   sign-up page.
6. **Authorisation is checked in the api layer**, from the session, before the service is called
   (P-ADR-006's layers).

The pattern X3 holds how; a project selects it whenever it has accounts.

## Consequences
- A session store table and a little middleware in every project with accounts; logout and
  revocation work immediately (no token to wait out).
- Single sign-on (Entra ID, Google) is a project ADR that amends this decision.
- Existing projects adopt it with a project ADR or a standards update PR.
