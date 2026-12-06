// Tests for the S-013 O2 owner settings screen (`web/src/screens/OwnerSettings.tsx`),
// written against the interfaces in docs/plans/issue-42.md.
//
// Covers the web half of UC-004.AC3/AC4: the screen loads `GET /ui/api/settings` (the
// EX-WEB-16 view) and shows the slot length, time zone and phone; Save posts all five
// form fields (carrying the address and notification email from the view); a rejected
// save shows the EX-WEB-6 field errors; a successful save shows the "Settings saved"
// notice; the time-zone select is editable before the first save and read-only after it;
// and a failed load shows the EX-WEB-21 unexpected-error view. `bffGet`/`bffPost` are
// mocked at the module boundary, as in SlotList.test.tsx.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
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

beforeEach(() => {
  bffGetMock.mockReset();
  bffPostMock.mockReset();
});

function renderSettings(): void {
  render(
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

  it("[UC-004.AC3][UC-004.AC4] save posts all five fields carried from the view", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    bffPostMock.mockResolvedValue({
      ...VIEW,
      settings: { ...VIEW.settings, businessPhone: "09876 543210" },
    });
    renderSettings();
    await waitForLoaded();

    const phone = screen.getByLabelText(/phone/i);
    await userEvent.clear(phone);
    await userEvent.type(phone, "09876 543210");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() =>
      expect(bffPostMock).toHaveBeenCalledWith("/settings", {
        timeZone: "Europe/Amsterdam",
        slotLengthMinutes: 30,
        businessPhone: "09876 543210",
        businessAddress: "1 Main Street, Amsterdam",
        notificationEmail: "owner@example.com",
      }),
    );
    expect(await screen.findByText(/settings saved/i)).toBeInTheDocument();
  });

  it("[EX-WEB-6] shows the field errors from a rejected save", async () => {
    bffGetMock.mockResolvedValue(VIEW);
    bffPostMock.mockRejectedValue(
      new BffError(422, undefined, "4bf92f35", {
        slotLengthMinutes: "Choose an appointment length of 15, 30, 45 or 60 minutes.",
      }),
    );
    renderSettings();
    await waitForLoaded();

    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    expect(
      await screen.findByText(/Choose an appointment length of 15, 30, 45 or 60 minutes\./),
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
});
