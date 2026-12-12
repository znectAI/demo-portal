// Tests for the S-023 privacy-request BFF client (`web/src/lib/privacy.ts`), written
// against the interfaces in docs/plans/issue-39.md.
//
// The module exposes three helpers: `searchPrivacy` (GET the EX-WEB-18 search view),
// `exportPrivacy` (GET the CSV and hand it to the browser as an object-URL download
// named "customer-data.csv") and `deletePrivacy` (POST the delete with the CSRF token).
// The tests exercise only the public contract: a fetched URL/method/headers plus, for the
// export, the object-URL + anchor-click download the plan specifies.
import { afterEach, describe, expect, it, vi } from "vitest";

import { deletePrivacy, exportPrivacy, searchPrivacy } from "./privacy";
import { setCsrfToken } from "./csrf";

const EMAIL = "customer@example.com";
// Neutral name: the CSRF store's placeholder, not credential-shaped.
const CSRF_VALUE = "csrf-placeholder-value";

const TRACEPARENT = /^00-[0-9a-f]{32}-[0-9a-f]{16}-01$/;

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
  for (const [key, value] of Object.entries(headers)) {
    out[key.toLowerCase()] = String(value);
  }
  return out;
}

/** A minimal response stand-in that can parse as JSON, text or a blob. */
function responseOf(
  status: number,
  body: unknown,
  contentType = "application/json",
): Response {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: () => contentType },
    json: () =>
      typeof body === "string"
        ? Promise.reject(new SyntaxError("not json"))
        : Promise.resolve(body),
    text: () => Promise.resolve(text),
    blob: () => Promise.resolve(new Blob([text], { type: contentType })),
  } as unknown as Response;
}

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

function emailFromUrl(url: string): string {
  const marker = "email=";
  const index = url.indexOf(marker);
  if (index < 0) throw new Error(`no email query in ${url}`);
  return decodeURIComponent(url.slice(index + marker.length));
}

beforeEach(() => {
  setCsrfToken("");
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("searchPrivacy", () => {
  it("GETs the search view for the email, with a traceparent, and returns the body", async () => {
    const view = {
      email: EMAIL,
      count: 0,
      appointments: [],
      canDelete: true,
      deleteBlockedReason: null,
    };
    const { calls } = installFetch((call) => {
      expect(call.url).toContain("/ui/api/privacy/search?");
      expect(emailFromUrl(call.url)).toBe(EMAIL);
      expect(call.method ?? "GET").toBe("GET");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      return responseOf(200, view);
    });

    const result = await searchPrivacy(EMAIL);

    expect(result).toEqual(view);
    expect(calls).toHaveLength(1);
  });
});

describe("deletePrivacy", () => {
  it("POSTs the email with JSON, traceparent and the CSRF token", async () => {
    setCsrfToken(CSRF_VALUE);
    const notice = {
      notice: `Deleted the personal details on 2 appointments and 1 sent-email records for ${EMAIL}.`,
    };
    const { calls } = installFetch((call) => {
      expect(call.url).toBe("/ui/api/privacy/delete");
      expect(call.method ?? "GET").toBe("POST");
      expect(call.headers["content-type"]).toContain("application/json");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      expect(call.headers["x-csrf-token"]).toBe(CSRF_VALUE);
      return responseOf(200, notice);
    });

    const result = await deletePrivacy(EMAIL);

    expect(result).toEqual(notice);
    expect(JSON.parse(calls[0].body as string)).toEqual({ email: EMAIL });
  });
});

describe("exportPrivacy", () => {
  it("fetches the CSV and hands the browser an object-URL download", async () => {
    const objectUrlSpy = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock-url");
    const revokeSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    let clickedAnchor: HTMLAnchorElement | null = null;
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(function (this: HTMLAnchorElement) {
        clickedAnchor = this;
      });

    const csv = "reference,date_time\nAPT-0001,2026-12-01 14:00";
    const { calls } = installFetch((call) => {
      expect(call.url).toContain("/ui/api/privacy/export?");
      expect(emailFromUrl(call.url)).toBe(EMAIL);
      expect(call.method ?? "GET").toBe("GET");
      expect(call.headers["traceparent"]).toMatch(TRACEPARENT);
      return responseOf(200, csv, "text/csv");
    });

    await exportPrivacy(EMAIL);

    expect(calls).toHaveLength(1);
    expect(objectUrlSpy).toHaveBeenCalledTimes(1);
    expect(objectUrlSpy).toHaveBeenCalledWith(expect.any(Blob));
    expect(clickSpy).toHaveBeenCalledTimes(1);
    expect(revokeSpy).toHaveBeenCalledWith("blob:mock-url");
    expect(clickedAnchor?.getAttribute("download")).toBe("customer-data.csv");
    expect(clickedAnchor?.getAttribute("href")).toBe("blob:mock-url");
  });
});