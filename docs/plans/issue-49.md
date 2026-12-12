Status: ready

Use case: UC-001
Criteria: UC-001.AC12
Pattern: P2
Spec impact: none

## Summary

Add the two BFF-side anti-abuse checks to `POST /ui/api/bookings` (UC-001 Confirm): an
in-memory sliding-window rate limit of 10 booking attempts per IP per hour, and a Cloudflare
Turnstile token verification before the request is mapped to a booking command. A rate-limited and
a CAPTCHA-failed request both return the EX-WEB-10 / EX-WEB-11 error views, and the P3 Review
screen renders them. After any failed Confirm, P3 resets the Turnstile widget (`resetCaptcha()`) so
the next attempt sends a fresh token.

## Interfaces

`POST /ui/api/bookings` — request body unchanged (already carries `captchaToken: str | null`).
Before the `BookingCommand` is built or the Google free/busy re-check runs, the route now:

1. Computes the caller IP (`request.client.host`) and records the attempt with
   `booking_rate_limiter.attempt(ip, now)`. If it returns `False` (the 11th attempt inside the
   window) → `422` with the EX-WEB-10 view:
   `{"error": {"reference": "<8 hex>", "kind": "rateLimited", "message": "Too many attempts. Please try again later or call 01234 567890.", "returnTo": null, "keepDetails": true}}`.
2. If `settings.turnstile_secret_key` is non-empty: verify `payload.captchaToken` with
   `turnstile.verify_token`. A missing token or a `False` result → `422` with the EX-WEB-11 view:
   `{"error": {"reference": "<8 hex>", "kind": "captchaFailed", "message": "We couldn't check that you're not a robot. Please try again or call 01234 567890.", "returnTo": null, "keepDetails": true}}`.
   An empty secret (local dev / CI) skips verification and the request proceeds.

All other responses (201, 409 slot-taken, 422 field errors / email-limit) are unchanged. Both new
responses are plain JSON `JSONResponse` bodies, like the existing email-limit and slot-taken views.

`app/api/rate_limit.py` (new, stdlib only):
- `BOOKING_RATE_LIMIT = 10`, `BOOKING_RATE_WINDOW = timedelta(hours=1)`.
- `class RateLimiter` — `__init__(self, *, limit: int = BOOKING_RATE_LIMIT, window: timedelta = BOOKING_RATE_WINDOW)`;
  `attempt(self, key: str, now: datetime) -> bool` (prunes entries older than the window from the
  per-key `deque`, returns `True` and records `now` while fewer than `limit` entries remain,
  returns `False` without recording when the window already holds `limit` attempts);
  `clear(self) -> None` (empties all keys, for tests/fixtures).

`app/integrations/turnstile.py` (new, httpx owner):
- `TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"`.
- `verify_token(*, token: str, secret: str, client: httpx.Client | None = None) -> bool` — POSTs
  form-encoded `secret` and `response=token`; returns `True` only for HTTP 200 with JSON
  `success == true`; any other status, `success: false`, malformed body or request error returns
  `False` (fail closed).

`app/config.py`: add `turnstile_secret_key: SecretStr = SecretStr("")` (empty default, like the
Google/email secrets). `.env.example`: add `TURNSTILE_SECRET_KEY=`.

`web/src/screens/Review.tsx` (P3): widen the 422 guard so `error.kind` in `{"limitReached",
"rateLimited", "captchaFailed"}` renders the same message-plus-reference alert above Confirm
(screens.md "2 upcoming already / too many attempts / CAPTCHA failed" state) and stays on P3.
Call `resetCaptcha()` once inside the `catch` handler (replacing the 409-only call) so **every**
failed Confirm — 409, any 422, 5xx and network — resets the widget for the next attempt.

## Files to change

- `.env.example` — add `TURNSTILE_SECRET_KEY=`.
- `app/config.py` — add the `turnstile_secret_key` setting (X5).
- `app/api/rate_limit.py` — new sliding-window `RateLimiter` + `booking_rate_limiter` singleton.
- `app/integrations/turnstile.py` — new Turnstile `verify_token` client.
- `app/api/web_bff.py` — add `Request` param; run the rate limit then CAPTCHA checks before
  constructing `BookingCommand`; return EX-WEB-10/11 views.
- `tests/test_anti_abuse.py` — new unit tests for `RateLimiter` and `verify_token`.
- `tests/test_booking_api.py` — clear `booking_rate_limiter` in the autouse `_clean` fixture; add
  the endpoint tests for UC-001.AC12 / EX-WEB-10 / EX-WEB-11.
- `web/src/screens/Review.tsx` — render `rateLimited` / `captchaFailed` 422 kinds; reset the
  widget (`resetCaptcha()`) on every failed Confirm.
- `web/src/screens/Review.test.tsx` — tests for the two new P3 error views, each asserting
  `resetCaptcha()` ran.

## Size

Files: 9
Diff lines: ~360 (rate limiter + turnstile client + route wiring + frontend guard, tests included)

## Steps

```yaml
- id: S1
  title: Configuration and in-memory rate limiter
  depends_on: []
  files: [.env.example, app/config.py, app/api/rate_limit.py]
  done_when: Settings exposes turnstile_secret_key (empty default) and RateLimiter allows 10
    attempts per key per hour then refuses the 11th, is independent per key, and clear() resets it
- id: S2
  title: Turnstile verify client
  depends_on: []
  files: [app/integrations/turnstile.py]
  done_when: verify_token returns True for {"success": true}, False for {"success": false} and for
    transport/HTTP errors, against an httpx.MockTransport
- id: S3
  title: Wire the checks into Confirm
  depends_on: [S1, S2]
  files: [app/api/web_bff.py]
  done_when: POST /ui/api/bookings returns 422 rateLimited on the 11th attempt and 422 captchaFailed
    on a failed/missing token when a secret is configured, and skips CAPTCHA when it is empty
- id: S4
  title: P3 rate-limited and CAPTCHA-failed views
  depends_on: [S3]
  files: [web/src/screens/Review.tsx]
  done_when: Review renders the backend message + reference for rateLimited and captchaFailed 422s
    and stays on P3, and calls resetCaptcha() after every failed Confirm (409, 422, 5xx, network)
```

## Acceptance criteria

- **UC-001.AC12** — Given 10 booking attempts from one IP in the last hour, an 11th attempt is
  refused with a "too many attempts, please try later or call" message (EX-WEB-10), and a failed
  CAPTCHA also blocks Confirm (EX-WEB-11) before any booking is written or Google is queried.

## Test plan

- `tests/test_booking_api.py::test_booking_422_rate_limited` — `@pytest.mark.req("UC-001.AC12",
  "NFR-9", "EX-WEB-10")`: 10 successful posts then an 11th returns 422 with the EX-WEB-10 body
  byte-for-byte; nothing is written.
- `tests/test_booking_api.py::test_booking_422_captcha_failed` — `@pytest.mark.req("UC-001.AC12",
  "NFR-9", "EX-WEB-11")`: with a secret set and `verify_token` monkeypatched to `False`, one post
  returns 422 with the EX-WEB-11 body; a missing token is also refused.
- `tests/test_anti_abuse.py::test_rate_limiter_11th_attempt_refused` — `@pytest.mark.req("NFR-9")`:
  10 attempts allowed, 11th refused, per-key independence, window eviction, `clear()`.
- `tests/test_anti_abuse.py::test_turnstile_verify_token_*` — `@pytest.mark.req("NFR-9")`:
  success / rejected / unavailable via `httpx.MockTransport`.
- `web/src/screens/Review.test.tsx` — two tests titled `[EX-WEB-10]` and `[EX-WEB-11]`: a 422 with
  `kind` `rateLimited` / `captchaFailed` shows the message + reference above Confirm, stays on P3,
  and asserts `resetCaptcha()` was called. The existing `[EX-WEB-8]` 409 test keeps its
  `resetCaptcha()` assertion; the implementation resets in the shared `catch`, so the same test
  doubles as evidence the other failing paths (fields, kind-less 422, 5xx, network) reset too.
- Existing `tests/test_booking_api.py` tests keep passing unchanged: the `_clean` fixture clears
  `booking_rate_limiter`, and an empty `turnstile_secret_key` skips verification.

## Risks and assumptions

- **In-memory, single process** (matches the overview's single-process assumptions): the window
  resets on restart and is per process. Tests must clear `booking_rate_limiter` in the autouse
  fixture because every `TestClient` request shares the `testclient` peer IP.
- **Client IP** is `request.client.host` (the direct peer). Behind a TLS-terminating proxy that is
  the proxy, not the customer; a trusted-proxy `X-Forwarded-For` read is a later change.
- **Fail-closed when configured**: any non-`success` Turnstile result, including the provider being
  unreachable, blocks Confirm as `captchaFailed`. An empty secret skips verification (local dev /
  CI), continuing S-010's "accepted and ignored" behaviour until keys are provided.
- **422, not 429**: NFR-9 does not fix a status; 422 keeps the two rejections on the same
  `error`-view branch the UI already renders for email-limit, consistent with constitution rule 12.
- The Turnstile **site key stays the web's build-time `TURNSTILE_SITE_KEY`** (S-026); this story
  adds only the server-side secret and verification.
- `resetCaptcha()` and its mock already exist (`web/src/components/Turnstile.tsx`, S-026); S4 only
  moves the call site so it runs on every failed Confirm. It is a no-op when the widget is inert
  (empty site key) or absent, so the reset never throws.

Ready.