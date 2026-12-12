// Tests for the S-002 BFF client (`web/src/lib/bff.ts`), written against the
// interfaces in docs/plans/issue-32.md.
//
// Covers NFR-10 / P-ADR-007 (every `/ui/api` call carries a fresh, valid W3C
// `traceparent`) and EX-WEB-21 / P-ADR-007 (a problem+json `traceId` becomes a
// BffError whose `reference` is its first 8 characters, else the call's own
// trace id). The global `fetch` is replaced by a recorder that captures the URL,
// method, headers and body, so the tests exercise only the public
// `bffGet`/`bffPost`/`newTraceparent` contract.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { BFF_BASE, BffError, bffGet, bffPost, newTraceparent } from "./bff";
import { setCsrfToken } from "./csrf";

const HEX32 = /^[0-9a-f]{32}$/;
const HEX16 = /^[0-9a-f]{16}$/;
const HEX8 = /^[0-9a-f]{8}$/;
const TRACEPARENT = /^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/;

// Neutral name: a placeholder value, not credential-shaped.
const CSRF_VALUE = "csrf-placeholder-value";

interface CapturedCall {
  url: string;
  method: string | undefined;
  headers: Record<string, string>;
  body: unknown;
}

/** The trace id part of a `00-<trace-id>-<span-id>-01` header. */
function traceIdFrom(header: string | undefined): string {
  // The traceparent contract guarantees the split; a missing header is a bug
  // this helper surfaces loudly rather than swallowing.
  if (!header) throw new Error("no traceparent header captured");
  return header.split("-")[1];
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

/**
 * Replace `globalThis.fetch` with a recorder that hands the impl a minimal
 * `Response`-shaped object. The response exposes `ok`/`status` and both
 * `.json()` and `.text()`, so the client may branch on either and parse the
 * body either way (problem+json is parsed best-effort).
 */
function installFetch(handler: (call: CapturedCall) => Response | Promise<Response>) {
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
  return { fn, calls };
}

/**
 * A minimal stand-in for the fetch `Response`. When `body` is already an
 * object, `.json()` resolves it and `.text()` its JSON rendering; when `body`
 * is a raw string, `.json()` rejects (so a glassy implementation's `.json()`
 * best-effort path is exercised) and `.text()` returns it verbatim.
 */
function responseOf(status: number, body: unknown): Response {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    json: () =>
      typeof body === "string"
        ? Promise.reject(new SyntaxError(`Unexpected token in JSON: ${body.slice(0, 16)}`))
        : Promise.resolve(body),
    text: () => Promise.resolve(text),
  } as unknown as Response;
}

/** Resolve a bff call and return the BffError it must have rejected with. */
async function expectBffError(promise: Promise<unknown>): Promise<BffError> {
  let error: unknown;
  let resolved = false;
  try {
    await promise;
    resolved = true;
  } catch (caught) {
    error = caught;
  }
  if (resolved) {
    throw new Error("expected the bff call to reject with BffError, but it resolved");
  }
  expect(error).toBeInstanceOf(BffError);
  return error as BffError;
}

beforeEach(() => {
  // The CSRF store is a module variable shared across the tests in this file.
  setCsrfToken("");
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("BFF base", () => {
  it("[NFR-10] targets the /ui/api base", () => {
    expect(BFF_BASE).toBe("/ui/api");
  });
});

describe("newTraceparent", () => {
  it("[NFR-10] traceparent is valid W3C form", () => {
    const traceparent = newTraceparent();
    expect(traceparent.traceId).toMatch(HEX32);
    expect(traceparent.spanId).toMatch(HEX16);
    expect(traceparent.header).toBe(`00-${traceparent.traceId}-${traceparent.spanId}-01`);
    expect(traceparent.header).toMatch(TRACEPARENT);
  });

  it("[NFR-10] sends a fresh traceparent on each call", () => {
    const first = newTraceparent();
    const second = newTraceparent();
    expect(first.header).not.toBe(second.header);
    expect(first.traceId).not.toBe(second.traceId);
  });
});

describe("bffGet", () => {
  it("[NFR-10] calls GET /ui/api/<path> with a fresh traceparent and returns the parsed body", async () => {
    const { fn, calls } = installFetch((call) => {
      expect(call.url).toBe("/ui/api/slots");
      expect(call.method ?? "GET").toBe("GET");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      return responseOf(200, { days: [] });
    });

    const result = await bffGet<{ days: never[] }>("/slots");

    expect(result).toEqual({ days: [] });
    expect(fn).toHaveBeenCalledTimes(1);
    expect(calls).toHaveLength(1);
  });

  it("[NFR-10] two calls carry distinct traceparents", async () => {
    const { calls } = installFetch(() => responseOf(200, {}));

    await bffGet<unknown>("/slots");
    await bffGet<unknown>("/slots");

    const first = calls[0].headers["traceparent"];
    const second = calls[1].headers["traceparent"];
    expect(first).toMatch(TRACEPARENT);
    expect(second).toMatch(TRACEPARENT);
    expect(first).not.toBe(second);
  });
});

describe("bffPost", () => {
  it("[NFR-10] posts JSON with content-type and a fresh traceparent", async () => {
    const { calls } = installFetch((call) => {
      expect(call.url).toBe("/ui/api/slots");
      expect(call.method ?? "GET").toBe("POST");
      expect(call.headers["content-type"]).toContain("application/json");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      return responseOf(201, { accepted: true });
    });

    const result = await bffPost<{ accepted: boolean }>("/slots", { slot: "x" });

    expect(result).toEqual({ accepted: true });
    expect(JSON.parse(calls[0].body as string)).toEqual({ slot: "x" });
  });

  it("[NFR-10] posts without a body still sets content-type and traceparent", async () => {
    const { calls } = installFetch(() => responseOf(204, {}));

    await bffPost<unknown>("/slots");

    expect(calls[0].headers["content-type"]).toContain("application/json");
    expect(calls[0].headers["traceparent"]).toMatch(TRACEPARENT);
  });
});

describe("BffError", () => {
  it("[EX-WEB-21] maps a 500 traceId to its first 8 characters", async () => {
    installFetch(() => responseOf(500, { traceId: "4bf92f3577b34da6a3ce929d0e0e4736" })); // pragma: allowlist secret

    const error = await expectBffError(bffGet<unknown>("/slots"));

    expect(error).toBeInstanceOf(Error);
    expect(error.status).toBe(500);
    expect(error.traceId).toBe("4bf92f3577b34da6a3ce929d0e0e4736"); // pragma: allowlist secret
    expect(error.reference).toBe("4bf92f35");
    expect(error.fieldErrors).toEqual({});
  });

  it("[EX-WEB-21] parses problem+json fieldErrors", async () => {
    installFetch(() =>
      responseOf(422, {
        traceId: "4bf92f3577b34da6a3ce929d0e0e4736", // pragma: allowlist secret
        fieldErrors: { name: "Enter a name.", email: "Enter a valid email." },
      }),
    );

    const error = await expectBffError(bffPost<unknown>("/slots", {}));

    expect(error.status).toBe(422);
    expect(error.fieldErrors).toEqual({
      name: "Enter a name.",
      email: "Enter a valid email.",
    });
  });

  it("[EX-WEB-9] surfaces the structured error kind, message and reference", async () => {
    installFetch(() =>
      responseOf(422, {
        error: {
          reference: "4bf92f35",
          kind: "limitReached",
          message: "You already have 2 upcoming appointments. Please call 01234 567890 to book another.",
          returnTo: null,
          keepDetails: true,
        },
      }),
    );

    const error = await expectBffError(bffPost<unknown>("/bookings", {}));

    expect(error.status).toBe(422);
    expect(error.kind).toBe("limitReached");
    expect(error.message).toBe(
      "You already have 2 upcoming appointments. Please call 01234 567890 to book another.",
    );
    expect(error.reference).toBe("4bf92f35");
    expect(error.fieldErrors).toEqual({});
  });

  it("[EX-WEB-21] falls back to the call's own trace id when the body has no traceId", async () => {
    const { calls } = installFetch(() => responseOf(500, { title: "boom" }));

    const error = await expectBffError(bffGet<unknown>("/slots"));

    expect(error.traceId).toBeUndefined();
    expect(error.reference).toBe(traceIdFrom(calls[0].headers["traceparent"]).slice(0, 8));
    expect(error.reference).toMatch(HEX8);
  });

  it("[EX-WEB-21] a non-2xx non-JSON body still throws a BffError (best effort)", async () => {
    installFetch(() => responseOf(502, "Bad Gateway"));

    const error = await expectBffError(bffGet<unknown>("/slots"));

    expect(error.status).toBe(502);
    expect(error.traceId).toBeUndefined();
    expect(error.reference).toMatch(HEX8);
    expect(error.fieldErrors).toEqual({});
  });

  it("[NFR-10] a rejected fetch throws a BffError with status 0", async () => {
    const { calls } = installFetch(() => {
      throw new TypeError("network down");
    });

    const error = await expectBffError(bffGet<unknown>("/slots"));

    expect(error.status).toBe(0);
    expect(error.traceId).toBeUndefined();
    expect(error.reference).toBe(traceIdFrom(calls[0].headers["traceparent"]).slice(0, 8));
  });
});

describe("CSRF token header", () => {
  it("[NFR-8] bffPost sends X-CSRF-Token when a token is set", async () => {
    setCsrfToken(CSRF_VALUE);

    const { calls } = installFetch(() => responseOf(200, {}));
    await bffPost<unknown>("/settings", { slotLengthMinutes: 45 });

    expect(calls[0].headers["x-csrf-token"]).toBe(CSRF_VALUE);
  });

  it("[NFR-8] bffPost omits X-CSRF-Token when no token is set", async () => {
    const { calls } = installFetch(() => responseOf(200, {}));
    await bffPost<unknown>("/settings", { slotLengthMinutes: 45 });

    expect(calls[0].headers["x-csrf-token"]).toBeUndefined();
  });

  it("[NFR-8] bffGet never sends X-CSRF-Token", async () => {
    setCsrfToken(CSRF_VALUE);

    const { calls } = installFetch(() => responseOf(200, {}));
    await bffGet<unknown>("/settings");

    expect(calls[0].headers["x-csrf-token"]).toBeUndefined();
  });
});