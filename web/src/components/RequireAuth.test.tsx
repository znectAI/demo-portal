// Tests for the S-007 owner auth guard (`web/src/components/RequireAuth.tsx`),
// written against the interfaces in docs/plans/issue-35.md.
//
// Covers: a resolved session renders the children; a missing session redirects to
// /owner/login; a stale session cookie that the backend rejected redirects to
// /owner/login?expired=1. `fetchSession` is mocked at the module boundary.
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
  document.cookie = "session=; Path=/";
});

describe("RequireAuth", () => {
  it("[UC-004.AC1] renders children when the session is authenticated", async () => {
    fetchSessionMock.mockResolvedValue({ email: "owner@example.com", role: "owner" });
    renderGuard();
    expect(await screen.findByText("Owner settings home")).toBeInTheDocument();
  });

  it("[UC-004.AC1] redirects to /owner/login without a flag when there is no session", async () => {
    fetchSessionMock.mockResolvedValue(null);
    renderGuard();
    expect(await screen.findByText("no-flag")).toBeInTheDocument();
  });

  it("[UC-004.AC1] redirects with ?expired=1 when a stale cookie was rejected", async () => {
    document.cookie = "session=stale-value; Path=/";
    fetchSessionMock.mockResolvedValue(null);
    renderGuard();
    expect(await screen.findByText("expired-flag")).toBeInTheDocument();
  });
});
