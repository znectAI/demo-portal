// Tests for the S-007 owner BFF client (`web/src/lib/auth.ts`), written against the
// interfaces in docs/plans/issue-35.md.
//
// Covers login (POST /ui/api/login with email/password/code and a W3C traceparent,
// 200 -> {csrfToken}, 401 -> a typed LoginError {kind, message, reference?}) and
// fetchSession (GET /ui/api/session, 200 -> an authenticated read, 401 -> either an
// expired read when the body is EX-WEB-15, or an anonymous read). The global fetch is
// replaced by a recorder, as in bff.test.ts.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchSession, login } from "./auth";
import { getCsrfToken, setCsrfToken } from "./csrf";

const TRACEPARENT = /^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/;

// Neutral names: plaintext phrases, not credential-shaped literals.
const PHRASE = "correct horse battery staple";
const CSRF_VALUE = "csrf-placeholder-value";

interface CapturedCall {
  url: string;
  method: string | undefined;
  headers: Record<string, string>;
  body: unknown;
}

function requestUrl(input: RequestInfo | URL): string {
  if (typeof input === "string") return input;
  if (input instanceof URL) return input.toString();
  return input.url;
}

function headersOf(headers: RequestInit["headers"]): Record<string, string> {
  const out: Record<string, string> = {};
  if (!headers) return out;
  if (headers instanceof Headers) {
    headers.forEach((value, key) => {
      out[key.toLowerCase()] = value;
    });
    return out;
  }
  if (Array.isArray(headers)) {
    for (const [key, value] of headers) out[key.toLowerCase()] = String(value);
    return out;
  }
  for (const [key, value] of Object.entries(headers)) {
    out[key.toLowerCase()] = String(value);
  }
  return out;
}

function installFetch(handler: (call: CapturedCall) => Response | Promise<Response>): {
  calls: CapturedCall[];
} {
  const calls: CapturedCall[] = [];
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const call: CapturedCall = {
      url: requestUrl(input),
      method: init?.method,
      headers: headersOf(init?.headers),
      body: init?.body,
    };
    calls.push(call);
    return Promise.resolve().then(() => handler(call));
  });
  vi.stubGlobal("fetch", fn);
  return { calls };
}

function responseOf(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () => Promise.resolve(body),
  } as unknown as Response;
}

beforeEach(() => {
  // The CSRF store is a module variable shared across the tests in this file.
  setCsrfToken("");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("auth.login", () => {
  it("[UC-004.AC1] posts email/password/code with a traceparent and returns the csrfToken", async () => {
    const { calls } = installFetch((call) => {
      expect(call.url).toBe("/ui/api/login");
      expect(call.method ?? "GET").toBe("POST");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      expect(call.headers["content-type"]).toContain("application/json");
      expect(JSON.parse(call.body as string)).toEqual({
        email: "owner@example.com",
        password: PHRASE,
        code: "123456",
      });
      return responseOf(200, {
        email: "owner@example.com",
        role: "owner",
        csrfToken: CSRF_VALUE,
      });
    });

    const result = await login("owner@example.com", PHRASE, "123456");

    expect(result).toEqual({ csrfToken: CSRF_VALUE });
    expect(calls).toHaveLength(1);
  });

  it("[NFR-8] stores the csrf token returned by login", async () => {
    installFetch(() =>
      responseOf(200, { email: "owner@example.com", role: "owner", csrfToken: CSRF_VALUE }),
    );

    await login("owner@example.com", PHRASE, "123456");

    expect(getCsrfToken()).toBe(CSRF_VALUE);
  });

  it("[UC-004.AC1] maps a 401 invalid body to a LoginError with kind and message", async () => {
    installFetch(() =>
      responseOf(401, {
        error: { kind: "invalid", message: "The email, password or code is not right." },
      }),
    );

    await expect(() => login("owner@example.com", PHRASE, "123456")).rejects.toMatchObject({
      kind: "invalid",
      message: "The email, password or code is not right.",
    });
  });

  it("[UC-004.AC1] maps a 401 locked body to a LoginError with reference, kind and message", async () => {
    installFetch(() =>
      responseOf(401, {
        error: { kind: "locked", reference: "4bf92f35", message: "Too many failed attempts." },
      }),
    );

    await expect(() => login("owner@example.com", PHRASE, "123456")).rejects.toMatchObject({
      kind: "locked",
      reference: "4bf92f35",
      message: "Too many failed attempts.",
    });
  });
});

describe("auth.fetchSession", () => {
  it("[UC-004.AC1] returns an authenticated read for a 200 session payload", async () => {
    installFetch((call) => {
      expect(call.url).toBe("/ui/api/session");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      return responseOf(200, { email: "owner@example.com", role: "owner", csrfToken: CSRF_VALUE });
    });

    await expect(fetchSession()).resolves.toEqual({
      kind: "authenticated",
      email: "owner@example.com",
      role: "owner",
      csrfToken: CSRF_VALUE,
    });
  });

  it("[NFR-8] restores the csrf token from /session after a reload", async () => {
    // A reload loses the in-memory token; fetchSession must re-read it from the BFF.
    setCsrfToken("");
    installFetch(() =>
      responseOf(200, { email: "owner@example.com", role: "owner", csrfToken: CSRF_VALUE }),
    );

    await fetchSession();

    expect(getCsrfToken()).toBe(CSRF_VALUE);
  });

  it("[UC-004.AC1] returns expired when the BFF rejects a session with sessionExpired", async () => {
    installFetch(() =>
      responseOf(401, {
        error: {
          kind: "sessionExpired",
          message: "You were logged out after 8 hours without activity. Please log in again.",
        },
      }),
    );

    await expect(fetchSession()).resolves.toEqual({ kind: "expired" });
  });

  it("[UC-004.AC1] returns anonymous on a 401 without a sessionExpired reason", async () => {
    installFetch(() => responseOf(401, {}));

    await expect(fetchSession()).resolves.toEqual({ kind: "anonymous" });
  });
});
