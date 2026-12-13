// Tests for the S-022 P5 privacy-notice screen (`web/src/screens/PrivacyNotice.tsx`),
// written against the interfaces in docs/plans/issue-47.md.
//
// Covers UC-007.AC1's web half: the screen fetches `bffGet<PrivacyNoticeView>("/privacy")`
// and, in the ready state, renders an <h1> "Privacy notice" plus the three notice facts —
// details used only to deliver the appointment and never for marketing, appointments
// anonymised after 12 months, and how to contact the business (phone + address) — and a
// "‹ Back" control that returns to the previous screen. It also pins EX-WEB-21's error
// state (the generic "Something went wrong." alert) and the one-<h1> contract that the
// heading is present in every state (loading / error / ready).
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { bffGet } from "../lib/bff";
import { PrivacyNotice } from "./PrivacyNotice";

vi.mock("../lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/bff")>();
  return { ...actual, bffGet: vi.fn() };
});

const bffGetMock = vi.mocked(bffGet);

/** The `/ui/api/privacy` view model the screen reads through `bffGet` (EX-WEB-12). */
interface PrivacyNoticeView {
  contact: { phone: string; address: string };
  retentionMonths: number;
}

const PHONE = "020 7946 0958";
const ADDRESS = "1 High Street, London SW1A 1AA";

const VIEW: PrivacyNoticeView = {
  contact: { phone: PHONE, address: ADDRESS },
  retentionMonths: 12,
};

beforeEach(() => {
  bffGetMock.mockReset();
});

/** Render `/privacy` at the given history entries (defaults to a lone `/privacy`). */
function renderPrivacy(initialEntries: string[] = ["/privacy"]): void {
  render(
    <MemoryRouter initialEntries={initialEntries}>
      <Routes>
        <Route path="/" element={<div>Pick a time</div>} />
        <Route path="/privacy" element={<PrivacyNotice />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("PrivacyNotice", () => {
  it("[UC-007.AC1] fetches the view and renders the heading and the three notice facts", async () => {
    bffGetMock.mockResolvedValue(VIEW);

    renderPrivacy();

    expect(
      await screen.findByRole("heading", { level: 1, name: "Privacy notice" }),
    ).toBeInTheDocument();
    expect(bffGetMock).toHaveBeenCalledWith("/privacy");

    // The three AC1 facts, with the contact values from the view.
    expect(
      screen.getByText(/deliver your appointment, and never for marketing/),
    ).toBeInTheDocument();
    expect(screen.getByText(/anonymised after 12 months/)).toBeInTheDocument();
    expect(
      screen.getByText(/call 020 7946 0958 or write to 1 High Street, London SW1A 1AA\./),
    ).toBeInTheDocument();
  });

  it("[UC-007.AC1] shows the heading while the notice is still loading", () => {
    bffGetMock.mockImplementation(() => new Promise<PrivacyNoticeView>(() => undefined));
    renderPrivacy();

    expect(
      screen.getByRole("heading", { level: 1, name: "Privacy notice" }),
    ).toBeInTheDocument();
  });

  it("[EX-WEB-21] renders the error view when the fetch fails", async () => {
    bffGetMock.mockRejectedValue(new Error("network down"));
    renderPrivacy();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Something went wrong. Please try again.",
    );
    // The one-<h1> contract holds in the error state too (screens.md / App.test.tsx).
    expect(
      screen.getByRole("heading", { level: 1, name: "Privacy notice" }),
    ).toBeInTheDocument();
  });

  it("[UC-007.AC1] the Back control returns to the previous screen", async () => {
    const user = userEvent.setup();
    bffGetMock.mockResolvedValue(VIEW);

    // Two history entries so `useNavigate()(-1)` has somewhere to go (/privacy is the
    // last entry, so the router starts there and Back returns to "/").
    renderPrivacy(["/", "/privacy"]);

    await user.click(await screen.findByText(/back/i));
    expect(await screen.findByText("Pick a time")).toBeInTheDocument();
  });

  it("[ADR-005] AC6 renders the notice inside the shared card shell (one h1 in the main)", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderPrivacy();

    const heading = await screen.findByRole("heading", { level: 1, name: "Privacy notice" });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);

    const main = screen.getByRole("main");
    expect(main.contains(heading)).toBe(true);
    expect(main.textContent).toContain("anonymised after 12 months");
  });
});