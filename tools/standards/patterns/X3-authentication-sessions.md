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
