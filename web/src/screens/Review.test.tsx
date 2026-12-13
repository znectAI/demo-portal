// Tests for the S-026 P3 "Check and confirm" screen (`web/src/screens/Review.tsx`),
// written against the interfaces in docs/plans/issue-70.md (S2).
//
// The screen reads the chosen slot and the entered details from the in-memory holder
// (redirecting to P1 when either is missing), fetches the EX-WEB-7 booking-form for the
// display-only slot label and the reminder options, and on Confirm POSTs the EX-WEB-3
// command (with the Turnstile `captchaToken`) to `/ui/api/bookings`. `bffGet`, `bffPost`
// and the `booking`/`Turnstile` helpers are mocked at the module boundary, so the tests
// exercise only the screen's contract: the 201 → P4 happy path, the 409 slot-taken path,
// the 422 limit and field-error paths, and the 5xx/network unexpected-error path.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { getCaptchaToken, resetCaptcha } from "../components/Turnstile";
import { BffError, bffGet, bffPost } from "../lib/bff";
import {
  clearBooking,
  clearSlot,
  getDetails,
  getSlot,
  setConfirmation,
  setSlotTakenNotice,
} from "../lib/booking";
import { Review } from "./Review";

vi.mock("../lib/booking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/booking")>();
  return {
    ...actual,
    getSlot: vi.fn(),
    getDetails: vi.fn(),
    clearBooking: vi.fn(),
    setConfirmation: vi.fn(),
    clearSlot: vi.fn(),
    setSlotTakenNotice: vi.fn(),
  };
});

vi.mock("../lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/bff")>();
  return { ...actual, bffGet: vi.fn(), bffPost: vi.fn() };
});

vi.mock("../components/Turnstile", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../components/Turnstile")>();
  return {
    ...actual,
    getCaptchaToken: vi.fn(),
    resetCaptcha: vi.fn(),
    Turnstile: function Turnstile() {
      return <div data-testid="turnstile-widget" />;
    },
  };
});

const getSlotMock = vi.mocked(getSlot);
const getDetailsMock = vi.mocked(getDetails);
const clearBookingMock = vi.mocked(clearBooking);
const setConfirmationMock = vi.mocked(setConfirmation);
const clearSlotMock = vi.mocked(clearSlot);
const setSlotTakenNoticeMock = vi.mocked(setSlotTakenNotice);
const bffGetMock = vi.mocked(bffGet);
const bffPostMock = vi.mocked(bffPost);
const getCaptchaTokenMock = vi.mocked(getCaptchaToken);
const resetCaptchaMock = vi.mocked(resetCaptcha);

const SLOT = { start: "2026-12-01T08:00:00Z", end: "2026-12-01T08:30:00Z" };
const DETAILS = {
  name: "A. Customer",
  email: "customer@example.com",
  phone: "",
  note: "",
  reminder: "15_min",
};

const CONFIRMATION = {
  reference: "APT-0001",
  dateTime: "Tuesday 1 December, 09:00",
  cancelNote: "To cancel or change, please call 01234 567890",
};

/** The `/ui/api/booking-form` view model the screen reads through `bffGet` (EX-WEB-7). */
const FORM_VIEW = {
  slot: "2026-12-01T08:00:00Z",
  slotLabel: "Tuesday 1 December, 09:00",
  noteMaxLength: 500,
  reminderOptions: [
    { value: "15_min", label: "15 minutes before", default: true },
    { value: "1_hour", label: "1 hour before", default: false },
    { value: "24_hours", label: "24 hours before", default: false },
    { value: "none", label: "No reminder", default: false },
  ],
  privacyNoticeUrl: "/privacy",
};

const NAME_MSG = "Enter a name of 2 to 100 characters.";
const EMAIL_MSG = "Enter a valid email address, like name@example.com.";

function renderReview(): void {
  render(
    <MemoryRouter initialEntries={["/book/review"]}>
      <Routes>
        <Route path="/" element={<div>Pick a time</div>} />
        <Route path="/book/details" element={<div>Your details</div>} />
        <Route path="/book/review" element={<Review />} />
        <Route path="/book/done" element={<div>You&apos;re booked</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  getSlotMock.mockReset();
  getDetailsMock.mockReset();
  clearBookingMock.mockReset();
  setConfirmationMock.mockReset();
  clearSlotMock.mockReset();
  setSlotTakenNoticeMock.mockReset();
  bffGetMock.mockReset();
  bffPostMock.mockReset();
  getCaptchaTokenMock.mockReset();
  resetCaptchaMock.mockReset();

  getSlotMock.mockReturnValue(SLOT);
  getDetailsMock.mockReturnValue(DETAILS);
  bffGetMock.mockResolvedValue(FORM_VIEW);
  getCaptchaTokenMock.mockReturnValue("token");
});

describe("Review", () => {
  it("redirects to P1 when no slot has been chosen", async () => {
    getSlotMock.mockReturnValue(null);
    renderReview();

    expect(await screen.findByText("Pick a time")).toBeInTheDocument();
    expect(bffGetMock).not.toHaveBeenCalled();
  });

  it("redirects to P1 when the entered details are missing", async () => {
    getDetailsMock.mockReturnValue(null);
    renderReview();

    expect(await screen.findByText("Pick a time")).toBeInTheDocument();
    expect(bffGetMock).not.toHaveBeenCalled();
  });

  it("renders the review summary from the slot, details and reminder option", async () => {
    renderReview();

    expect(await screen.findByRole("button", { name: /confirm/i })).toBeInTheDocument();
    // The slot label (a "When" row) plus the entered details.
    expect(screen.getAllByText("Tuesday 1 December, 09:00").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("A. Customer")).toBeInTheDocument();
    expect(screen.getByText("customer@example.com")).toBeInTheDocument();
    // Phone and note are both empty, so each renders the "—" placeholder.
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("15 minutes before").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByRole("link", { name: /edit details/i })).toHaveAttribute(
      "href",
      "/book/details",
    );
    expect(screen.getByTestId("turnstile-widget")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm/i })).toBeInTheDocument();
  });

  it("[UC-001.AC2][EX-WEB-3] a valid confirm posts the command with the captcha token and opens P4", async () => {
    const user = userEvent.setup();
    bffPostMock.mockResolvedValue({ confirmation: CONFIRMATION });

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(bffPostMock).toHaveBeenCalledOnce();
    expect(bffPostMock).toHaveBeenCalledWith("/bookings", {
      name: "A. Customer",
      email: "customer@example.com",
      phone: "",
      note: "",
      reminder: "15_min",
      slot: "2026-12-01T08:00:00Z",
      captchaToken: "token",
    });
    expect(clearBookingMock).toHaveBeenCalledOnce();
    expect(setConfirmationMock).toHaveBeenCalledWith(CONFIRMATION, "customer@example.com");
    expect(await screen.findByText("You're booked")).toBeInTheDocument();
  });

  it("[UC-001.AC5][EX-WEB-8] a 409 slot-taken response clears the slot, sets the notice and returns to P1", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(new BffError(409, undefined, "4bf92f35", {}));

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(await screen.findByText("Pick a time")).toBeInTheDocument();
    expect(clearSlotMock).toHaveBeenCalledOnce();
    expect(setSlotTakenNoticeMock).toHaveBeenCalledOnce();
    expect(resetCaptchaMock).toHaveBeenCalledOnce();
    // The narrow clear keeps the entered details for P2; the full clear never runs.
    expect(clearBookingMock).not.toHaveBeenCalled();
  });

  it("[EX-WEB-9] a 422 limit response shows the message + reference in an alert and stays on P3", async () => {
    const user = userEvent.setup();
    const limitMessage = "You already have 2 upcoming appointments. Please call us on 555-0100.";
    bffPostMock.mockRejectedValue(
      new BffError(422, undefined, "4bf92f35", {}, "limitReached", limitMessage),
    );

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("555-0100");
    expect(alert).toHaveTextContent("4bf92f35");

    // Stays on P3: the Confirm button is still there and no navigation happened.
    expect(screen.getByRole("button", { name: /confirm/i })).toBeInTheDocument();
    expect(screen.queryByText("You're booked")).not.toBeInTheDocument();
    expect(screen.queryByText("Pick a time")).not.toBeInTheDocument();
    expect(clearSlotMock).not.toHaveBeenCalled();
  });

  it("[EX-WEB-9] a kind-less 422 (slot no longer available) shows its title, not the email-limit message", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(
      new BffError(422, undefined, "4bf92f35", {}, undefined, undefined, "This time is no longer available."),
    );

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This time is no longer available.");
    expect(alert).not.toHaveTextContent(/2 upcoming appointments/i);
  });

  it("[EX-WEB-9] a kind-less 422 with no title is an unexpected error, never the limit message", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(new BffError(422, undefined, "4bf92f35", {}));

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(await screen.findByText(/Something went wrong/i)).toBeInTheDocument();
    expect(screen.queryByText(/2 upcoming appointments/i)).not.toBeInTheDocument();
  });

  it("[UC-001.AC2] Edit details goes back to P2 inside the app (no page reload)", async () => {
    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("link", { name: /edit details/i }));
    expect(await screen.findByText("Your details")).toBeInTheDocument();
  });

  it("[EX-WEB-6] a 422 fieldErrors response shows the field messages and stays on P3", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(
      new BffError(422, undefined, "4bf92f35", { name: NAME_MSG, email: EMAIL_MSG }),
    );

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(await screen.findByText(NAME_MSG)).toBeInTheDocument();
    expect(screen.getByText(EMAIL_MSG)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /confirm/i })).toBeInTheDocument();
    expect(screen.queryByText("You're booked")).not.toBeInTheDocument();
  });

  it("[EX-WEB-10] a 422 rateLimited response shows the message + reference and resets the captcha", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(
      new BffError(
        422,
        undefined,
        "4bf92f35",
        {},
        "rateLimited",
        "Too many attempts. Please try again later or call 01234 567890.",
      ),
    );

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Too many attempts. Please try again later or call 01234 567890.");
    expect(alert).toHaveTextContent("4bf92f35");

    // Stays on P3 and the widget is reset so the next attempt sends a fresh token.
    expect(screen.getByRole("button", { name: /confirm/i })).toBeInTheDocument();
    expect(screen.queryByText("You're booked")).not.toBeInTheDocument();
    expect(screen.queryByText("Pick a time")).not.toBeInTheDocument();
    expect(resetCaptchaMock).toHaveBeenCalledOnce();
  });

  it("[EX-WEB-11] a 422 captchaFailed response shows the message + reference and resets the captcha", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(
      new BffError(
        422,
        undefined,
        "4bf92f35",
        {},
        "captchaFailed",
        "We couldn't check that you're not a robot. Please try again or call 01234 567890.",
      ),
    );

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("We couldn't check that you're not a robot. Please try again or call 01234 567890.");
    expect(alert).toHaveTextContent("4bf92f35");

    expect(screen.getByRole("button", { name: /confirm/i })).toBeInTheDocument();
    expect(screen.queryByText("You're booked")).not.toBeInTheDocument();
    expect(screen.queryByText("Pick a time")).not.toBeInTheDocument();
    expect(resetCaptchaMock).toHaveBeenCalledOnce();
  });

  it("[EX-WEB-21] a 5xx response shows the generic unexpected-error view", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(new BffError(500, undefined, "4bf92f35", {}));

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(await screen.findByText(/Something went wrong/i)).toBeInTheDocument();
    expect(screen.queryByText("You're booked")).not.toBeInTheDocument();
  });

  it("[EX-WEB-21] a network failure shows the generic unexpected-error view", async () => {
    const user = userEvent.setup();
    bffPostMock.mockRejectedValue(new BffError(0, undefined, "4bf92f35", {}));

    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(await screen.findByText(/Something went wrong/i)).toBeInTheDocument();
  });

  it("disables Confirm and shows Booking… while the request is in flight", async () => {
    type ConfirmationResponse = { confirmation: typeof CONFIRMATION };
    let resolveBooking: ((value: ConfirmationResponse) => void) | undefined;
    bffPostMock.mockImplementation(
      () => new Promise<ConfirmationResponse>((resolve) => (resolveBooking = resolve)),
    );

    const user = userEvent.setup();
    renderReview();
    await user.click(await screen.findByRole("button", { name: /confirm/i }));

    expect(screen.getByRole("button", { name: /booking/i })).toBeDisabled();

    resolveBooking?.({ confirmation: CONFIRMATION });
    expect(await screen.findByText("You're booked")).toBeInTheDocument();
  });

  it("AC3 shows the header band with the Confirm step current", async () => {
    renderReview();
    expect(await screen.findByRole("button", { name: /confirm/i })).toBeInTheDocument();

    expect(screen.getByRole("heading", { level: 1, name: "Check and confirm" })).toBeInTheDocument();
    const steps = screen.getByRole("list", { name: "Booking steps" });
    const items = within(steps).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[2]).toHaveTextContent("Confirm");
    expect(items[2]).toHaveAttribute("aria-current", "step");
  });

  it("AC4 shows the 'Your appointment' summary card with the slot label and reminder", async () => {
    renderReview();

    expect(await screen.findByText("Your appointment")).toBeInTheDocument();
    // The reminder "15 minutes before" now appears twice: in the details list and in the card.
    expect(screen.getAllByText("15 minutes before").length).toBeGreaterThanOrEqual(2);
    // The slot label is present (the summary card shows it in place of the old top line).
    expect(screen.getAllByText("Tuesday 1 December, 09:00").length).toBeGreaterThanOrEqual(1);
  });
});