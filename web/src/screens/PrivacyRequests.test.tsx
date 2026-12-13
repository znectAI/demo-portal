// Tests for the S-023 O3 "Privacy requests" screen (`web/src/screens/PrivacyRequests.tsx`),
// written against the interfaces in docs/plans/issue-39.md.
//
// The screen owns the web half of UC-007.AC2/AC3/AC4: it searches by email (showing each
// matching appointment's date/time, status, name, phone and note, or the no-match message),
// triggers the CSV download, shows the upcoming-appointment blocked reason, and deletes via
// an explicit confirmation step before rendering the EX-WEB-20 notice. The `privacy` client
// is mocked at the module boundary, as OwnerSettings.test.tsx mocks `bff`.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { deletePrivacy, exportPrivacy, searchPrivacy } from "../lib/privacy";
import { PrivacyRequests } from "./PrivacyRequests";

vi.mock("../lib/privacy", () => ({
  searchPrivacy: vi.fn(),
  exportPrivacy: vi.fn(),
  deletePrivacy: vi.fn(),
}));

const searchPrivacyMock = vi.mocked(searchPrivacy);
const exportPrivacyMock = vi.mocked(exportPrivacy);
const deletePrivacyMock = vi.mocked(deletePrivacy);

const EMAIL = "customer@example.com";

const BLOCKED_REASON =
  "This customer has an upcoming appointment. Cancel it in Google Calendar first, then delete.";

interface PrivacyAppointment {
  reference: string;
  dateTime: string;
  status: string;
  upcoming: boolean;
  name: string;
  phone: string;
  note: string;
}

interface PrivacySearchView {
  email: string;
  count: number;
  appointments: PrivacyAppointment[];
  canDelete: boolean;
  deleteBlockedReason: string | null;
}

const BLOCKED_RESULTS: PrivacySearchView = {
  email: EMAIL,
  count: 2,
  appointments: [
    {
      reference: "APT-0007",
      dateTime: "Tuesday 1 December, 09:00",
      status: "Booked",
      upcoming: true,
      name: "A. Customer",
      phone: "01234 567890",
      note: "",
    },
    {
      reference: "APT-0003",
      dateTime: "Wednesday 4 November, 11:00",
      status: "Cancelled",
      upcoming: false,
      name: "A. Customer",
      phone: "",
      note: "Back pain",
    },
  ],
  canDelete: false,
  deleteBlockedReason: BLOCKED_REASON,
};

const CAN_DELETE_RESULTS: PrivacySearchView = {
  email: EMAIL,
  count: 1,
  appointments: [
    {
      reference: "APT-0001",
      dateTime: "Tuesday 1 December, 09:00",
      status: "Booked",
      upcoming: false,
      name: "A. Customer",
      phone: "01234 567890",
      note: "",
    },
  ],
  canDelete: true,
  deleteBlockedReason: null,
};

const EMPTY_RESULTS: PrivacySearchView = {
  email: "nobody@example.com",
  count: 0,
  appointments: [],
  canDelete: true,
  deleteBlockedReason: null,
};

const NOTICE =
  "Deleted the personal details on 1 appointments and 0 sent-email records for customer@example.com.";

beforeEach(() => {
  searchPrivacyMock.mockReset();
  exportPrivacyMock.mockReset();
  deletePrivacyMock.mockReset();
});

function renderPrivacy(): ReturnType<typeof render> {
  return render(
    <MemoryRouter>
      <PrivacyRequests />
    </MemoryRouter>,
  );
}

async function searchFor(email: string): Promise<void> {
  await userEvent.type(screen.getByLabelText(/email/i), email);
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
}

async function waitForResults(): Promise<void> {
  await screen.findByText("APT-0007");
}

describe("PrivacyRequests", () => {
  it("[UC-007.AC2] renders the search form and the matching appointment rows", async () => {
    searchPrivacyMock.mockResolvedValue(BLOCKED_RESULTS);
    renderPrivacy();

    expect(screen.getByRole("heading", { name: /privacy requests/i, level: 1 })).toBeInTheDocument();
    await searchFor(EMAIL);
    await waitForResults();

    expect(searchPrivacyMock).toHaveBeenCalledWith(EMAIL);
    // Each appointment's date/time, status, name, phone and note are shown.
    expect(screen.getByText("APT-0007")).toBeInTheDocument();
    expect(screen.getByText("Tuesday 1 December, 09:00")).toBeInTheDocument();
    expect(screen.getByText("Booked")).toBeInTheDocument();
    expect(screen.getByText("01234 567890")).toBeInTheDocument();
    expect(screen.getByText("APT-0003")).toBeInTheDocument();
    expect(screen.getByText("Wednesday 4 November, 11:00")).toBeInTheDocument();
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
    expect(screen.getByText("Back pain")).toBeInTheDocument();
  });

  it("[UC-007.AC2] shows the no-match message when nothing is found", async () => {
    searchPrivacyMock.mockResolvedValue(EMPTY_RESULTS);
    renderPrivacy();

    await searchFor("nobody@example.com");

    expect(await screen.findByText("No appointments found for that email.")).toBeInTheDocument();
  });

  it("[UC-007.AC4] shows the blocked reason and hides the delete button", async () => {
    searchPrivacyMock.mockResolvedValue(BLOCKED_RESULTS);
    renderPrivacy();

    await searchFor(EMAIL);
    await waitForResults();

    expect(screen.getByText(BLOCKED_REASON)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).not.toBeInTheDocument();
  });

  it("[UC-007.AC4] deletes only after the confirmation step, then shows the notice", async () => {
    searchPrivacyMock.mockResolvedValue(CAN_DELETE_RESULTS);
    deletePrivacyMock.mockResolvedValue({ notice: NOTICE });
    renderPrivacy();

    await searchFor(EMAIL);
    await screen.findByText("APT-0001");

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Confirm delete" }));

    await waitFor(() => expect(deletePrivacyMock).toHaveBeenCalledWith(EMAIL));
    expect(await screen.findByText(NOTICE)).toBeInTheDocument();
  });

  it("[UC-007.AC4] cancel aborts the delete", async () => {
    searchPrivacyMock.mockResolvedValue(CAN_DELETE_RESULTS);
    renderPrivacy();

    await searchFor(EMAIL);
    await screen.findByText("APT-0001");

    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));

    expect(deletePrivacyMock).not.toHaveBeenCalled();
    expect(screen.queryByRole("button", { name: "Confirm delete" })).not.toBeInTheDocument();
  });

  it("[UC-007.AC3] Download triggers the CSV download for the searched email", async () => {
    searchPrivacyMock.mockResolvedValue(CAN_DELETE_RESULTS);
    exportPrivacyMock.mockResolvedValue(undefined);
    renderPrivacy();

    await searchFor(EMAIL);
    await screen.findByText("APT-0001");

    await userEvent.click(screen.getByRole("button", { name: "Download" }));

    expect(exportPrivacyMock).toHaveBeenCalledWith(EMAIL);
  });

  it("[ADR-005] renders inside the shared card shell with a single h1", () => {
    renderPrivacy();

    const heading = screen.getByRole("heading", { level: 1, name: /privacy requests/i });
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(screen.getByRole("main").contains(heading)).toBe(true);
  });
});