Draft: no reference implementation yet. `argon2-cffi` for hashing (P-ADR-009's parameters),
`pyotp` for TOTP, `segno` for the enrolment QR code. Sessions in a `sessions` table (opaque id =
`secrets.token_urlsafe(32)`, stored as its SHA-256). A FastAPI dependency
`app/api/auth.py:require_role(role)` reads the cookie, loads the session, checks idle and absolute
expiry and the CSRF header on unsafe methods. The first account: `python -m app.cli create-owner
--email ...` (prompts for the password; prints the QR code once).
