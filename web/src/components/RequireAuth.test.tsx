// Tests for the S-007 owner auth guard (`web/src/components/RequireAuth.tsx`),
// written against the interfaces in docs/plans/issue-35.md.
//
// Covers: an authenticated read renders the children; an anonymous read redirects to
// /owner/login; an expired read (the BFF rejected a session cookie, EX-WEB-15)
// redirects to /owner/login?expired=1. The decision comes from `fetchSession`, never
// from `document.cookie` (the cookie is HttpOnly), so it is mocked at the module
// boundary.
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useSearchParams } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { fetchSession } from "../lib/auth";
import { RequireAuth } from "./RequireAuth";

vi.mock("../lib/auth", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/auth")>();
  return { ...actual, fetchSession: vi.fn() };
});

const fetchSessionMock = vi.mocked(fetchSession);

/** A tiny probe that names the current `expired` search param so tests can assert it. */
function LoginProbe() {
  const [params] = useSearchParams();
  return <div>{params.get("expired") === "1" ? "expired-flag" : "no-flag"}</div>;
}

function renderGuard(initialPath = "/owner") {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route
          path="/owner"
          element={
            <RequireAuth>
              <div>Owner settings home</div>
            </RequireAuth>
          }
        />
        <Route path="/owner/login" element={<LoginProbe />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  fetchSessionMock.mockReset();
});

describe("RequireAuth", () => {
  it("[UC-004.AC1] renders children when the session is authenticated", async () => {
    fetchSessionMock.mockResolvedValue({
      kind: "authenticated",
      email: "owner@example.com",
      role: "owner",
      csrfToken: "csrf-placeholder-value",
    });
    renderGuard();
    expect(await screen.findByText("Owner settings home")).toBeInTheDocument();
  });

  it("[UC-004.AC1] redirects to /owner/login without a flag when there is no session", async () => {
    fetchSessionMock.mockResolvedValue({ kind: "anonymous" });
    renderGuard();
    expect(await screen.findByText("no-flag")).toBeInTheDocument();
  });

  it("[UC-004.AC1] redirects with ?expired=1 when the BFF reports an expired session", async () => {
    fetchSessionMock.mockResolvedValue({ kind: "expired" });
    renderGuard();
    expect(await screen.findByText("expired-flag")).toBeInTheDocument();
  });
});
