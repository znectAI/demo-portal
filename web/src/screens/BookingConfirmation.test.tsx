// Tests for the S-026 P4 "You're booked" screen
// (`web/src/screens/BookingConfirmation.tsx`), written against the interfaces in
// docs/plans/issue-70.md (S2).
//
// The screen reads the stored confirmation (the EX-WEB-2 view plus the email the
// message was sent to) from the in-memory holder, and redirects to P1 when none is
// stored (e.g. a reload or a direct visit). `getConfirmation` is mocked at the module
// boundary, so the tests exercise only the screen's render contract.
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getConfirmation } from "../lib/booking";
import { BookingConfirmation } from "./BookingConfirmation";

vi.mock("../lib/booking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/booking")>();
  return { ...actual, getConfirmation: vi.fn() };
});

const getConfirmationMock = vi.mocked(getConfirmation);

const CONFIRMED = {
  view: {
    reference: "APT-0001",
    dateTime: "Tuesday 1 December, 09:00",
    cancelNote: "To cancel or change, please call 01234 567890",
  },
  email: "customer@example.com",
};

function renderConfirmation(): void {
  render(
    <MemoryRouter initialEntries={["/book/done"]}>
      <Routes>
        <Route path="/" element={<div>Pick a time</div>} />
        <Route path="/book/done" element={<BookingConfirmation />} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  getConfirmationMock.mockReset();
});

describe("BookingConfirmation", () => {
  it("[UC-001.AC2][EX-WEB-2] renders the date, time, reference, email and the cancel note", () => {
    getConfirmationMock.mockReturnValue(CONFIRMED);

    renderConfirmation();

    expect(screen.getByRole("heading", { name: /you're booked/i })).toBeInTheDocument();
    expect(screen.getByText("Tuesday 1 December, 09:00")).toBeInTheDocument();
    expect(screen.getByText(/APT-0001/)).toBeInTheDocument();
    expect(
      screen.getByText(/on its way to customer@example\.com/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText("To cancel or change, please call 01234 567890"),
    ).toBeInTheDocument();
  });

  it("[UC-001.AC2] redirects to P1 when no confirmation has been stored", async () => {
    getConfirmationMock.mockReturnValue(null);

    renderConfirmation();

    expect(await screen.findByText("Pick a time")).toBeInTheDocument();
  });

  it("AC3 shows the P4 header band (title only, no step indicator)", () => {
    getConfirmationMock.mockReturnValue(CONFIRMED);

    renderConfirmation();

    expect(screen.getByRole("heading", { level: 1, name: /you're booked/i })).toBeInTheDocument();
    // Steps (Time/Details/Confirm) are only on P1–P3; P4 is done.
    expect(screen.queryByRole("list", { name: "Booking steps" })).not.toBeInTheDocument();
  });
});