/** Owner-authentication BFF client (S-007, S5).
 *
 * `login` posts the O1 form to `/ui/api/login` and returns the CSRF token on a 200,
 * or rejects with a typed `LoginError {kind, message, reference?}` parsed from the
 * EX-WEB-13 (invalid) / EX-WEB-14 (locked) error body. `fetchSession` asks
 * `/ui/api/session` for the current owner session and resolves a discriminated
 * `SessionRead` (P-ADR-009). Every call carries a fresh W3C `traceparent` (P-ADR-007),
 * like the rest of the `/ui/api` surface.
 */

import { BFF_BASE, newTraceparent } from "./bff";
import { setCsrfToken } from "./csrf";

/** A login failure in the UI's own terms (EX-WEB-13 invalid / EX-WEB-14 locked). */
export class LoginError extends Error {
  readonly kind: string;
  readonly reference: string | undefined;

  constructor(kind: string, message: string, reference?: string) {
    super(message);
    this.name = "LoginError";
    this.kind = kind;
    this.reference = reference;
  }
}

/** The owner session as the BFF reports it (`GET /ui/api/session`). */
export interface OwnerSession {
  email: string;
  role: string;
  csrfToken: string;
}

/**
 * The three outcomes of asking the BFF for the current owner session: an owned
 * session, a rejected (expired/unknown) session-cookie, or no cookie at all. The
 * cookie is HttpOnly, so JavaScript cannot read it — the BFF's 401 reason (`kind:
 * "sessionExpired"`, EX-WEB-15) is the only signal of the distinction.
 */
export type SessionRead =
  | ({ kind: "authenticated" } & OwnerSession)
  | { kind: "expired" }
  | { kind: "anonymous" };

/** The login response the O1 screen consumes: the CSRF token (P-ADR-009). */
export interface LoginResult {
  csrfToken: string;
}

/** Headers every `/ui/api` call sends: a fresh W3C `traceparent` (P-ADR-007). */
function headersWithTrace(): Headers {
  const trace = newTraceparent();
  const headers = new Headers();
  headers.set("traceparent", trace.header);
  return headers;
}

/** Parse an `{ "error": {kind, message, reference?} }` body into a `LoginError`. */
function toLoginError(body: unknown): LoginError {
  const error = (body as { error?: { kind?: unknown; message?: unknown; reference?: unknown } })
    ?.error;
  if (error && typeof error.kind === "string" && typeof error.message === "string") {
    return new LoginError(
      error.kind,
      error.message,
      typeof error.reference === "string" ? error.reference : undefined,
    );
  }
  return new LoginError("unexpected", "Something went wrong. Please try again.");
}

/** `POST /ui/api/login` with the O1 form; 200 → the CSRF token, 401 → `LoginError`. */
export async function login(email: string, password: string, code: string): Promise<LoginResult> {
  const headers = headersWithTrace();
  headers.set("content-type", "application/json");

  const response = await fetch(`${BFF_BASE}/login`, {
    method: "POST",
    headers,
    body: JSON.stringify({ email, password, code }),
  });

  const body: unknown = await response.json();
  if (response.ok) {
    const { csrfToken } = body as { csrfToken: string };
    setCsrfToken(csrfToken);
    return { csrfToken };
  }
  throw toLoginError(body);
}

/** `GET /ui/api/session`; the owner session as one of the three `SessionRead` states. */
export async function fetchSession(): Promise<SessionRead> {
  const response = await fetch(`${BFF_BASE}/session`, {
    method: "GET",
    headers: headersWithTrace(),
  });

  if (response.ok) {
    const { email, role, csrfToken } = (await response.json()) as OwnerSession;
    setCsrfToken(csrfToken);
    return { kind: "authenticated", email, role, csrfToken };
  }

  if (response.status === 401) {
    const body = await response.json().catch(() => ({}));
    const kind = (body as { error?: { kind?: unknown } })?.error?.kind;
    return kind === "sessionExpired" ? { kind: "expired" } : { kind: "anonymous" };
  }

  throw new Error(`Unexpected session response: ${response.status}`);
}