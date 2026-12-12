// Tests for the S-026 S2 route wiring (the "Routes" interface in docs/plans/issue-70.md):
// `/book/review` must resolve to the real P3 `Review` screen and `/book/done` to the real
// P4 `BookingConfirmation` screen, replacing the two `ScreenPlaceholder`s from S-002.
//
// The screen dependencies are mocked at the module boundary so the tests only assert that
// the router mounts the right component — a `Confirm` button (Review) or the "You're
// booked" heading (BookingConfirmation) rather than a bare placeholder heading.
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { bffGet } from "./lib/bff";
import { getConfirmation, getDetails, getSlot } from "./lib/booking";

vi.mock("./lib/booking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./lib/booking")>();
  return { ...actual, getSlot: vi.fn(), getDetails: vi.fn(), getConfirmation: vi.fn() };
});

vi.mock("./lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./lib/bff")>();
  return { ...actual, bffGet: vi.fn() };
});

vi.mock("./components/Turnstile", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./components/Turnstile")>();
  return {
    ...actual,
    getCaptchaToken: vi.fn(),
    resetCaptcha: vi.fn(),
    Turnstile: () => null,
  };
});

const getSlotMock = vi.mocked(getSlot);
const getDetailsMock = vi.mocked(getDetails);
const getConfirmationMock = vi.mocked(getConfirmation);
const bffGetMock = vi.mocked(bffGet);

const FORM_VIEW = {
  slot: "2026-12-01T08:00:00Z",
  slotLabel: "Tuesday 1 December, 09:00",
  noteMaxLength: 500,
  reminderOptions: [{ value: "15_min", label: "15 minutes before", default: true }],
  privacyNoticeUrl: "/privacy",
};

beforeEach(() => {
  getSlotMock.mockReset();
  getDetailsMock.mockReset();
  getConfirmationMock.mockReset();
  bffGetMock.mockReset();
});

describe("S-026 S2 routes", () => {
  it("/book/review renders the P3 Review screen, not a placeholder", async () => {
    getSlotMock.mockReturnValue({ start: "2026-12-01T08:00:00Z", end: "2026-12-01T08:30:00Z" });
    getDetailsMock.mockReturnValue({
      name: "A. Customer",
      email: "customer@example.com",
      phone: "",
      note: "",
      reminder: "15_min",
    });
    bffGetMock.mockResolvedValue(FORM_VIEW);

    render(
      <MemoryRouter initialEntries={["/book/review"]}>
        <App />
      </MemoryRouter>,
    );

    expect(await screen.findByRole("button", { name: /confirm/i })).toBeInTheDocument();
  });

  it("/book/done renders the P4 BookingConfirmation screen, not a placeholder", async () => {
    getConfirmationMock.mockReturnValue({
      view: {
        reference: "APT-0001",
        dateTime: "Tuesday 1 December, 09:00",
        cancelNote: "To cancel or change, please call 01234 567890",
      },
      email: "customer@example.com",
    });

    render(
      <MemoryRouter initialEntries={["/book/done"]}>
        <App />
      </MemoryRouter>,
    );

    // The P4 screen's own content (reference + date/time + email) — not the bare
    // "You're booked" placeholder heading, which would also match that assertion.
    expect(await screen.findByText("Tuesday 1 December, 09:00")).toBeInTheDocument();
    expect(screen.getByText(/APT-0001/)).toBeInTheDocument();
    expect(
      screen.getByText(/on its way to customer@example\.com/i),
    ).toBeInTheDocument();
  });
});