// Tests for the S-009 P2 "Your details" screen (`web/src/screens/BookingDetails.tsx`),
// written against the interfaces in docs/plans/issue-43.md (S3).
//
// Covers UC-001.AC6 (the design's web half): a missing name, a name shorter than 2 or longer
// than 100 characters, an invalid email, or a note longer than 500 characters shows the EX-WEB-6
// message at the field concerned (aria-invalid + aria-describedby, focus on the first error) and
// nothing is saved or sent — no `setDetails`, no `bffPost`, no navigation to /book/review. Also
// the EX-WEB-7 form view model (reminder default 15_min, noteMaxLength 500, privacy link), the
// redirect back to P1 when no slot is chosen, and BFF `fieldErrors` rendered like client errors.
import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BffError, bffGet, bffPost } from "../lib/bff";
import { getDetails, getSlot, setDetails } from "../lib/booking";
import { BookingDetails } from "./BookingDetails";

vi.mock("../lib/booking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/booking")>();
  return { ...actual, getSlot: vi.fn(), getDetails: vi.fn(), setDetails: vi.fn() };
});

vi.mock("../lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/bff")>();
  return { ...actual, bffGet: vi.fn(), bffPost: vi.fn() };
});

const getSlotMock = vi.mocked(getSlot);
const getDetailsMock = vi.mocked(getDetails);
const setDetailsMock = vi.mocked(setDetails);
const bffGetMock = vi.mocked(bffGet);
const bffPostMock = vi.mocked(bffPost);

// EX-WEB-6's exact field messages (identical to app/mapping/web_ui.py).
const NAME_MSG = "Enter a name of 2 to 100 characters.";
const EMAIL_MSG = "Enter a valid email address, like name@example.com.";
const NOTE_MSG = "Keep the note to 500 characters or fewer.";

const SLOT = { start: "2026-12-01T08:00:00Z", end: "2026-12-01T08:30:00Z" };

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

const NAME_LABEL = /name/i;
const EMAIL_LABEL = /email/i;
const NOTE_LABEL = /note/i;

function renderDetails(): void {
  render(
    <MemoryRouter initialEntries={["/book/details"]}>
      <Routes>
        <Route path="/" element={<div>Pick a time</div>} />
        <Route path="/book/details" element={<BookingDetails />} />
        <Route path="/book/review" element={<div>Check and confirm</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

/** Render with a chosen slot and a resolved form view, then wait for the form to appear. */
async function renderReadyForm(): Promise<void> {
  renderDetails();
  await screen.findByRole("button", { name: /continue/i });
}

/** Assert an EX-WEB-6 message is linked to its invalid field, and return that field. */
async function fieldError(field: RegExp, message: string): Promise<HTMLElement> {
  const messageNode = await screen.findByText(message);
  const input = screen.getByLabelText(field);
  expect(input).toHaveAttribute("aria-invalid", "true");
  expect(messageNode.id).toBeTruthy();
  expect(input.getAttribute("aria-describedby") ?? "").toContain(messageNode.id);
  return input;
}

beforeEach(() => {
  getSlotMock.mockReset();
  getDetailsMock.mockReset();
  setDetailsMock.mockReset();
  bffGetMock.mockReset();
  bffPostMock.mockReset();
  getSlotMock.mockReturnValue(SLOT);
  getDetailsMock.mockReturnValue(null);
  bffGetMock.mockResolvedValue(FORM_VIEW);
});

describe("BookingDetails", () => {
  it("[EX-WEB-7] renders the form view model with the 15_min default and the privacy link", async () => {
    await renderReadyForm();

    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.getByText("Tuesday 1 December, 09:00")).toBeInTheDocument();
    expect(screen.getByLabelText(NAME_LABEL)).toBeInTheDocument();
    expect(screen.getByLabelText(EMAIL_LABEL)).toHaveAttribute("type", "email");

    // noteMaxLength pins the 500-character cap on the note field.
    const noteField = screen.getByLabelText(NOTE_LABEL) as HTMLTextAreaElement;
    expect(noteField.maxLength).toBe(500);

    // The reminder radio group defaults to 15_min.
    expect(screen.getByRole("radio", { name: "15 minutes before" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "1 hour before" })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "24 hours before" })).not.toBeChecked();
    expect(screen.getByRole("radio", { name: "No reminder" })).not.toBeChecked();

    // The privacy-notice link uses the view's URL; "Change time" returns to P1.
    expect(screen.getByRole("link", { name: /privacy notice/i })).toHaveAttribute(
      "href",
      "/privacy",
    );
    expect(screen.getByRole("link", { name: /change time/i })).toHaveAttribute("href", "/");
  });

  it("[UC-001.AC6] navigates back to P1 when no slot has been chosen", async () => {
    getSlotMock.mockReturnValue(null);
    renderDetails();

    expect(await screen.findByText("Pick a time")).toBeInTheDocument();
    expect(bffGetMock).not.toHaveBeenCalled();
  });

  it("[UC-001.AC6] shows the name error when the name is missing and saves nothing", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    await user.type(screen.getByLabelText(EMAIL_LABEL), "customer@example.com");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    const nameField = await fieldError(NAME_LABEL, NAME_MSG);
    expect(nameField).toHaveFocus();
    expect(setDetailsMock).not.toHaveBeenCalled();
    expect(bffPostMock).not.toHaveBeenCalled();
    expect(screen.queryByText("Check and confirm")).not.toBeInTheDocument();
  });

  it("[UC-001.AC6] shows the name error when the name is shorter than 2 characters", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    await user.type(screen.getByLabelText(NAME_LABEL), "A");
    await user.type(screen.getByLabelText(EMAIL_LABEL), "customer@example.com");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    await fieldError(NAME_LABEL, NAME_MSG);
    expect(setDetailsMock).not.toHaveBeenCalled();
    expect(screen.queryByText("Check and confirm")).not.toBeInTheDocument();
  });

  it("[UC-001.AC6] shows the name error when the name is longer than 100 characters", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    await user.type(screen.getByLabelText(NAME_LABEL), "A".repeat(101));
    await user.type(screen.getByLabelText(EMAIL_LABEL), "customer@example.com");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    await fieldError(NAME_LABEL, NAME_MSG);
    expect(setDetailsMock).not.toHaveBeenCalled();
    expect(screen.queryByText("Check and confirm")).not.toBeInTheDocument();
  });

  it("[UC-001.AC6] shows the email error when the email is invalid", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    await user.type(screen.getByLabelText(NAME_LABEL), "A. Customer");
    await user.type(screen.getByLabelText(EMAIL_LABEL), "not-an-email");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    const emailField = await fieldError(EMAIL_LABEL, EMAIL_MSG);
    expect(emailField).toHaveFocus();
    expect(setDetailsMock).not.toHaveBeenCalled();
    expect(bffPostMock).not.toHaveBeenCalled();
    expect(screen.queryByText("Check and confirm")).not.toBeInTheDocument();
  });

  it("[UC-001.AC6] shows the note error when the note is longer than 500 characters", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    await user.type(screen.getByLabelText(NAME_LABEL), "A. Customer");
    await user.type(screen.getByLabelText(EMAIL_LABEL), "customer@example.com");
    // maxLength stops typed input at 500, so set the value programmatically to exercise the
    // client-side >500 check (defence in depth beyond the attribute).
    fireEvent.change(screen.getByLabelText(NOTE_LABEL), {
      target: { value: "x".repeat(501) },
    });
    await user.click(screen.getByRole("button", { name: /continue/i }));

    await fieldError(NOTE_LABEL, NOTE_MSG);
    expect(setDetailsMock).not.toHaveBeenCalled();
    expect(bffPostMock).not.toHaveBeenCalled();
    expect(screen.queryByText("Check and confirm")).not.toBeInTheDocument();
  });

  it("[UC-001.AC6] focuses the first invalid field when several fields are invalid", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    // Name left empty (first field) and email invalid (second field): the first error wins.
    await user.type(screen.getByLabelText(EMAIL_LABEL), "not-an-email");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    expect(await screen.findByText(NAME_MSG)).toBeInTheDocument();
    expect(screen.getByText(EMAIL_MSG)).toBeInTheDocument();
    expect(screen.getByLabelText(NAME_LABEL)).toHaveFocus();
  });

  it("[UC-001.AC6] a valid form stores the details and navigates to review without posting", async () => {
    const user = userEvent.setup();
    await renderReadyForm();

    await user.type(screen.getByLabelText(NAME_LABEL), "A. Customer");
    await user.type(screen.getByLabelText(EMAIL_LABEL), "customer@example.com");
    await user.click(screen.getByRole("button", { name: /continue/i }));

    expect(await screen.findByText("Check and confirm")).toBeInTheDocument();
    expect(setDetailsMock).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "A. Customer",
        email: "customer@example.com",
        reminder: "15_min",
      }),
    );
    expect(bffPostMock).not.toHaveBeenCalled();
  });

  it("[UC-001.AC6] renders BFF fieldErrors the same way as client errors", async () => {
    bffGetMock.mockRejectedValue(
      new BffError(422, undefined, "4bf92f35", {
        name: NAME_MSG,
        email: EMAIL_MSG,
        note: NOTE_MSG,
      }),
    );
    renderDetails();

    expect(await screen.findByText(NAME_MSG)).toBeInTheDocument();
    expect(screen.getByText(EMAIL_MSG)).toBeInTheDocument();
    expect(screen.getByText(NOTE_MSG)).toBeInTheDocument();
  });

  it("[UC-001.AC5] prefills the kept name, email, phone, note and reminder after a lost slot", async () => {
    getDetailsMock.mockReturnValue({
      name: "A. Customer",
      email: "customer@example.com",
      phone: "01234 567890",
      note: "Back pain",
      reminder: "1_hour",
    });

    await renderReadyForm();

    expect(screen.getByLabelText(NAME_LABEL)).toHaveValue("A. Customer");
    expect(screen.getByLabelText(EMAIL_LABEL)).toHaveValue("customer@example.com");
    expect(screen.getByLabelText(/phone/i)).toHaveValue("01234 567890");
    expect(screen.getByLabelText(/note/i)).toHaveValue("Back pain");
    expect(screen.getByRole("radio", { name: "1 hour before" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "15 minutes before" })).not.toBeChecked();
  });

  it("AC3 shows the header band with the Details step current", async () => {
    await renderReadyForm();

    expect(screen.getByRole("heading", { level: 1, name: "Your details" })).toBeInTheDocument();
    const steps = screen.getByRole("list", { name: "Booking steps" });
    const items = within(steps).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[1]).toHaveTextContent("Details");
    expect(items[1]).toHaveAttribute("aria-current", "step");
  });

  it("AC4 shows the summary card with the slot label and the reminder in place of the old line", async () => {
    await renderReadyForm();

    // The "Your appointment" card replaces the bare slot-label line above the form.
    expect(screen.getByText("Your appointment")).toBeInTheDocument();
    expect(screen.getByText("Tuesday 1 December, 09:00")).toBeInTheDocument();
    // The default reminder shows once as the selected radio and once as the card's Reminder row.
    expect(screen.getAllByText("15 minutes before")).toHaveLength(2);
  });
});