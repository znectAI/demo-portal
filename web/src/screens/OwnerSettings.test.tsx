// Tests for the S-013 + S-024 O2 owner settings screen (`web/src/screens/OwnerSettings.tsx`),
// written against the interfaces in docs/plans/issue-42.md and docs/plans/issue-50.md.
//
// Covers the web half of UC-004.AC2/AC3/AC4: the screen loads `GET /ui/api/settings` (the
// EX-WEB-16 view) and shows the slot length, time zone and phone; the Google Calendar status
// line and Connect/Reconnect action; the reconnect banner (only when `banner` is set); the
// editable "Address" and "Daily update and alerts to" fields (EX-WEB-17); and the
// "Appointments to check" count with its "Nothing to check." empty state. Save posts all five
// EX-WEB-17 fields with the *edited* address/email; a rejected save shows the EX-WEB-6 field
// errors; a successful save shows the "Settings saved" notice and the returned view. The full
// screen passes the NFR-6 axe accessibility check. `bffGet`/`bffPost` are mocked at the
// module boundary, as in SlotList.test.tsx.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { BffError, bffGet, bffPost } from "../lib/bff";
import { OwnerSettings } from "./OwnerSettings";

vi.mock("../lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/bff")>();
  return { ...actual, bffGet: vi.fn(), bffPost: vi.fn() };
});

const bffGetMock = vi.mocked(bffGet);
const bffPostMock = vi.mocked(bffPost);

interface SettingsView {
  banner: { kind: string; message: string } | null;
  google: { status: string; calendar: string; action: string };
  settings: {
    timeZone: string;
    timeZoneLocked: boolean;
    slotLengthMinutes: number;
    slotLengthOptions: number[];
    businessPhone: string;
    businessAddress: string;
    notificationEmail: string;
  };
  flaggedCount: number;
}

const RECONNECT_MESSAGE =
  "Google Calendar is disconnected, so new bookings can't reach it. Reconnect it.";

const VIEW: SettingsView = {
  banner: null,
  google: { status: "Disconnected", calendar: "primary", action: "Reconnect" },
  settings: {
    timeZone: "Europe/Amsterdam",
    timeZoneLocked: true,
    slotLengthMinutes: 30,
    slotLengthOptions: [15, 30, 45, 60],
    businessPhone: "01234 567890",
    businessAddress: "1 Main Street, Amsterdam",
    notificationEmail: "owner@example.com",
  },
  flaggedCount: 0,
};

const UNLOCKED_VIEW: SettingsView = {
  ...VIEW,
  settings: { ...VIEW.settings, timeZone: "", timeZoneLocked: false },
};

/** EX-WEB-16: `connection_status` revoked/expired — the banner is present. */
const BANNER_VIEW: SettingsView = {
  ...VIEW,
  banner: { kind: "reconnectGoogle", message: RECONNECT_MESSAGE },
};

/** EX-WEB-16: connected, with a calendar, so the status line is `status · calendar`. */
const CONNECTED_VIEW: SettingsView = {
  ...VIEW,
  banner: null,
  google: { status: "Connected", calendar: "primary", action: "Reconnect" },
};

/** EX-WEB-16: never connected, no calendar — status line is just `status`, action "Connect". */
const NOT_CONNECTED_VIEW: SettingsView = {
  ...VIEW,
  banner: null,
  google: { status: "Not connected", calendar: "", action: "Connect" },
};

/** The whole new surface at once: banner, status line, fields and a non-zero flagged count. */
const FULL_VIEW: SettingsView = { ...BANNER_VIEW, flaggedCount: 2 };

/** EX-WEB-4: the flagged appointments the screen lists when `flaggedCount > 0`. */
const FLAGGED: {
  flaggedAppointments: { name: string; phone: string; email: string; dateTime: string }[];
} = {
  flaggedAppointments: [
    {
      name: "A. Customer",
      phone: "01234 567890",
      email: "a@example.com",
      dateTime: "Friday 4 December, 14:00",
    },
    { name: "B. Customer", phone: "", email: "b@example.com", dateTime: "Friday 4 December, 15:00" },
  ],
};

beforeEach(() => {
  bffGetMock.mockReset();
  bffPostMock.mockReset();
});

function renderSettings(): ReturnType<typeof render> {
  return render(
    <MemoryRouter>
      <OwnerSettings />
    </MemoryRouter>,
  );
}

/** Wait until the form has loaded by its phone value. */
async function waitForLoaded(): Promise<void> {
  await screen.findByDisplayValue("01234 567890");
}

describe("OwnerSettings", () => {
  it("[UC-004.AC3] loads and shows the slot length, time zone and phone", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByRole("heading", { name: /settings/i, level: 1 })).toBeInTheDocument();
    expect(screen.getByLabelText(/phone/i)).toHaveValue("01234 567890");
    expect(screen.getByText(/30 minutes/i)).toBeInTheDocument();
    expect(screen.getByText(/Europe\/Amsterdam/)).toBeInTheDocument();
  });

  it("[UC-004.AC3][UC-004.AC4] save posts all five fields with the edited address and email", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    bffPostMock.mockResolvedValue({
      ...VIEW,
      settings: {
        ...VIEW.settings,
        businessPhone: "09876 543210",
        businessAddress: "2 New Road, London",
        notificationEmail: "owner@new.example.com",
      },
    });
    renderSettings();
    await waitForLoaded();

    const phone = screen.getByLabelText(/phone/i);
    await userEvent.clear(phone);
    await userEvent.type(phone, "09876 543210");

    const address = screen.getByLabelText(/address/i);
    await userEvent.clear(address);
    await userEvent.type(address, "2 New Road, London");

    const notificationEmail = screen.getByLabelText(/daily update and alerts to/i);
    await userEvent.clear(notificationEmail);
    await userEvent.type(notificationEmail, "owner@new.example.com");

    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() =>
      expect(bffPostMock).toHaveBeenCalledWith("/settings", {
        timeZone: "Europe/Amsterdam",
        slotLengthMinutes: 30,
        businessPhone: "09876 543210",
        businessAddress: "2 New Road, London",
        notificationEmail: "owner@new.example.com",
      }),
    );
    expect(await screen.findByText(/settings saved/i)).toBeInTheDocument();
    // A successful save re-renders the returned view: the edited address is still shown.
    expect(screen.getByLabelText(/address/i)).toHaveValue("2 New Road, London");
  });

  it("[EX-WEB-6][EX-WEB-17] shows the field errors (including address/email) from a rejected save", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    bffPostMock.mockRejectedValue(
      new BffError(422, undefined, "4bf92f35", {
        slotLengthMinutes: "Choose an appointment length of 15, 30, 45 or 60 minutes.",
        businessAddress: "Enter the business address.",
        notificationEmail: "Enter a valid email address, like name@example.com.",
      }),
    );
    renderSettings();
    await waitForLoaded();

    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    expect(
      await screen.findByText(/Choose an appointment length of 15, 30, 45 or 60 minutes\./),
    ).toBeInTheDocument();
    expect(screen.getByText("Enter the business address.")).toBeInTheDocument();
    expect(
      screen.getByText("Enter a valid email address, like name@example.com."),
    ).toBeInTheDocument();
  });

  it("[UC-004.AC4] the time-zone select is read-only after the first save", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByLabelText(/time\s*zone/i)).toBeDisabled();
  });

  it("[UC-004.AC4] the time-zone select is editable before the first save", async () => {
    bffGetMock.mockResolvedValue(UNLOCKED_VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByLabelText(/time\s*zone/i)).not.toBeDisabled();
  });

  it("[EX-WEB-21] shows the unexpected-error view when the settings fail to load", async () => {
    bffGetMock.mockRejectedValue(new BffError(0, undefined, "4bf92f35", {}));
    renderSettings();

    expect(await screen.findByText(/something went wrong/i)).toBeInTheDocument();
  });

  it("[EX-WEB-16] renders the address and notification email fields from the view", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByLabelText(/address/i)).toHaveValue("1 Main Street, Amsterdam");
    expect(screen.getByLabelText(/daily update and alerts to/i)).toHaveValue("owner@example.com");
  });

  it("[UC-004.AC2][EX-WEB-16] shows the reconnect banner with its message and link above the Google section", async () => {
    bffGetMock.mockResolvedValue(BANNER_VIEW);
    renderSettings();
    await waitForLoaded();

    const banner = screen.getByRole("alert");
    expect(within(banner).getByText(RECONNECT_MESSAGE)).toBeInTheDocument();
    expect(
      within(banner).getByRole("link", { name: "Reconnect Google Calendar" }),
    ).toHaveAttribute("href", "/ui/api/google-calendar/connect");

    const googleHeading = screen.getByRole("heading", { name: /google calendar/i, level: 2 });
    expect(
      banner.compareDocumentPosition(googleHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeGreaterThan(0);
  });

  it("[EX-WEB-16] hides the reconnect banner when connection_status is connected (banner null)", async () => {
    bffGetMock.mockResolvedValue(CONNECTED_VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("[EX-WEB-16] renders the 'Connected · primary' status line and the Reconnect link", async () => {
    bffGetMock.mockResolvedValue(CONNECTED_VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByText(/Connected\s*·\s*primary/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Reconnect" })).toHaveAttribute(
      "href",
      "/ui/api/google-calendar/connect",
    );
  });

  it("[EX-WEB-16] renders the 'Not connected' status line and the Connect link when never connected", async () => {
    bffGetMock.mockResolvedValue(NOT_CONNECTED_VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByRole("link", { name: "Connect Google Calendar" })).toHaveAttribute(
      "href",
      "/ui/api/google-calendar/connect",
    );
    // No calendar means no " · " separator: the status line is just the status.
    expect(screen.getByText(/Not connected/)).toBeInTheDocument();
  });

  it("[EX-WEB-16] renders 'Appointments to check (N)' when appointments are flagged", async () => {
    bffGetMock.mockResolvedValue({ ...VIEW, flaggedCount: 2 });
    renderSettings();
    await waitForLoaded();

    expect(
      screen.getByRole("heading", { name: "Appointments to check (2)", level: 2 }),
    ).toBeInTheDocument();
  });

  it("[EX-WEB-16] renders 'Nothing to check.' when nothing is flagged", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderSettings();
    await waitForLoaded();

    expect(
      screen.getByRole("heading", { name: "Appointments to check", level: 2 }),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing to check.")).toBeInTheDocument();
  });

  it(
    "[NFR-6] the full settings screen (banner, fields, flagged count) passes the axe scan",
    async () => {
      bffGetMock.mockResolvedValue(FULL_VIEW);
      const { container } = renderSettings();
      await waitForLoaded();

      // Pin the new regions first so the scan provably covers them once S-024 lands.
      expect(screen.getByRole("alert")).toBeInTheDocument();
      expect(screen.getByLabelText(/address/i)).toBeInTheDocument();
      expect(
        screen.getByRole("heading", { name: "Appointments to check (2)", level: 2 }),
      ).toBeInTheDocument();

      expect(await axe(container)).toHaveNoViolations();
    },
    // The screen renders the full IANA time-zone list (~400 options) plus every field, so
    // jest-axe's audit takes longer than vitest's 5 s default on a contended CI runner.
    15_000,
  );

  it("[UC-005.AC5] fetches and renders each flagged appointment when flaggedCount > 0", async () => {
    bffGetMock
      .mockResolvedValueOnce({ ...VIEW, flaggedCount: 2 })
      .mockResolvedValueOnce(FLAGGED as unknown as SettingsView);
    renderSettings();
    await waitForLoaded();

    expect(bffGetMock).toHaveBeenNthCalledWith(1, "/settings");
    expect(bffGetMock).toHaveBeenNthCalledWith(2, "/settings/flagged");

    expect(await screen.findByText("A. Customer")).toBeInTheDocument();
    expect(screen.getByText("01234 567890")).toBeInTheDocument();
    expect(screen.getByText("a@example.com")).toBeInTheDocument();
    expect(screen.getByText("Friday 4 December, 14:00")).toBeInTheDocument();
    expect(screen.getByText("B. Customer")).toBeInTheDocument();
    expect(screen.getByText("b@example.com")).toBeInTheDocument();
    expect(screen.getByText("Friday 4 December, 15:00")).toBeInTheDocument();

    expect(screen.getByText(/your calendar changed after these were booked/i)).toBeInTheDocument();
    expect(screen.getByText(/call the customer/i)).toBeInTheDocument();
    expect(screen.getByText(/delete the event to cancel/i)).toBeInTheDocument();
  });

  it("[UC-005.AC5] shows 'Nothing to check.' without fetching the flagged list at zero", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderSettings();
    await waitForLoaded();

    expect(screen.getByText("Nothing to check.")).toBeInTheDocument();
    expect(bffGetMock).not.toHaveBeenCalledWith("/settings/flagged");
  });

  it("[ADR-005] renders inside the shared card shell with a single h1", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    renderSettings();
    await waitForLoaded();

    const heading = screen.getByRole("heading", { level: 1, name: /settings/i });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("main").contains(heading)).toBe(true);
  });
});
