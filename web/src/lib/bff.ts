import { getCsrfToken } from "./csrf";

/** The backend-for-frontend base every client call is made relative to (P-ADR-003). */
export const BFF_BASE = "/ui/api";

/** A W3C `traceparent` and its parts (P-ADR-007). */
export interface Traceparent {
  header: string;
  traceId: string;
  spanId: string;
}

/** `bytes` bytes of lowercase hex, built from `crypto.getRandomValues`. */
function randomHex(bytes: number): string {
  const buf = new Uint8Array(bytes);
  crypto.getRandomValues(buf);
  let out = "";
  for (const byte of buf) {
    out += byte.toString(16).padStart(2, "0");
  }
  return out;
}

/**
 * A fresh trace context per call: 32 lowercase hex trace id, 16 lowercase hex
 * span id, header `00-<traceId>-<spanId>-01` (W3C Trace Context).
 */
export function newTraceparent(): Traceparent {
  const traceId = randomHex(16);
  const spanId = randomHex(8);
  return { header: `00-${traceId}-${spanId}-01`, traceId, spanId };
}

/** An error surfaced from a `/ui/api` call, in the UI's own terms (EX-WEB-21). */
export class BffError extends Error {
  readonly status: number;
  readonly traceId: string | undefined;
  readonly reference: string;
  readonly fieldErrors: Record<string, string>;
  /** The `error.kind` discriminant of a structured problem+json body (EX-WEB-8/9…). */
  readonly kind: string | undefined;
  /** The problem+json `title` (e.g. "This time is no longer available." on a kind-less 422). */
  readonly title: string | undefined;

  constructor(
    status: number,
    traceId: string | undefined,
    reference: string,
    fieldErrors: Record<string, string>,
    kind?: string,
    message?: string,
    title?: string,
  ) {
    super(message ?? `BFF request failed with status ${status}`);
    this.name = "BffError";
    this.status = status;
    this.traceId = traceId;
    this.reference = reference;
    this.fieldErrors = fieldErrors;
    this.kind = kind;
    this.title = title;
  }
}

/** Coerce an unknown problem+json `fieldErrors` value into a string record (best effort). */
function normalizeFieldErrors(value: unknown): Record<string, string> {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return {};
  }
  const out: Record<string, string> = {};
  for (const [key, val] of Object.entries(value as Record<string, unknown>)) {
    out[key] = String(val);
  }
  return out;
}

async function request<T>(path: string, init: RequestInit, trace: Traceparent): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("traceparent", trace.header);

  let response: Response;
  try {
    response = await fetch(`${BFF_BASE}${path}`, { ...init, headers });
  } catch {
    throw new BffError(0, undefined, trace.traceId.slice(0, 8), {});
  }

  if (response.ok) {
    return (await response.json()) as T;
  }

  // Best-effort problem+json (P-ADR-006): a non-JSON body still throws a BffError.
  let problem:
    | {
        traceId?: unknown;
        title?: unknown;
        fieldErrors?: unknown;
        error?: { kind?: unknown; message?: unknown; reference?: unknown };
      }
    | undefined;
  try {
    problem = (await response.json()) as typeof problem;
  } catch {
    problem = undefined;
  }

  const errorBody = problem?.error;
  const traceId = typeof problem?.traceId === "string" ? problem.traceId : undefined;
  const kind = typeof errorBody?.kind === "string" ? errorBody.kind : undefined;
  const message = typeof errorBody?.message === "string" ? errorBody.message : undefined;
  const title = typeof problem?.title === "string" ? problem.title : undefined;
  const reference =
    (typeof errorBody?.reference === "string" ? errorBody.reference : undefined) ??
    (traceId ?? trace.traceId).slice(0, 8);
  throw new BffError(
    response.status,
    traceId,
    reference,
    normalizeFieldErrors(problem?.fieldErrors),
    kind,
    message,
    title,
  );
}

/** `GET /ui/api/<path>`, with a fresh `traceparent` on every call. */
export function bffGet<T>(path: string): Promise<T> {
  return request<T>(path, { method: "GET" }, newTraceparent());
}

/** `POST /ui/api/<path>`, JSON body, `content-type` set and a fresh `traceparent`.
 *
 * Anchors any unsafe call to the session by sending `X-CSRF-Token` (NFR-8) — but only
 * when a token has been stored, so an anonymous or not-yet-loaded session still posts.
 */
export function bffPost<T>(path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  const csrfToken = getCsrfToken();
  if (csrfToken) {
    headers["x-csrf-token"] = csrfToken;
  }
  return request<T>(
    path,
    {
      method: "POST",
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    },
    newTraceparent(),
  );
}