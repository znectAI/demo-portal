// Tests for the S-008 P1 slot-list screen (`web/src/screens/SlotList.tsx`), written
// against the interfaces in docs/plans/issue-40.md and extended in S-009 (issue-43) with
// the per-day `slots` bounds and the P1 → P2 navigation.
//
// Covers UC-001.AC1's web half — the grouped day/time buttons rendered from `GET /ui/api/slots`
// (each button's accessible name is "<date>, HH:MM") and the loading message — UC-001.AC11's
// web half — the EX-WEB-5 empty state with the business phone — and the S-009 wiring: clicking
// a slot stores its UTC bounds (`setSlot`) and opens P2 (`/book/details`). `bffGet` and
// `setSlot` are mocked at the module boundary so the tests exercise only the screen's contract.
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { bffGet } from "../lib/bff";
import { setSlot, takeSlotTakenNotice } from "../lib/booking";
import { SlotList } from "./SlotList";

vi.mock("../lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/bff")>();
  return { ...actual, bffGet: vi.fn() };
});

vi.mock("../lib/booking", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/booking")>();
  return { ...actual, setSlot: vi.fn(), takeSlotTakenNotice: vi.fn() };
});

const bffGetMock = vi.mocked(bffGet);
const setSlotMock = vi.mocked(setSlot);
const takeSlotTakenNoticeMock = vi.mocked(takeSlotTakenNotice);

/** The `/ui/api/slots` view model the screen reads through `bffGet`. */
interface SlotListResponse {
  days: Array<{
    date: string;
    times: string[];
    slots: Array<{ start: string; end: string }>;
  }>;
  noSlots?: { message: string; businessPhone: string | null };
}

const PHONE = "01234 567890";

beforeEach(() => {
  bffGetMock.mockReset();
  setSlotMock.mockReset();
  takeSlotTakenNoticeMock.mockReset();
  takeSlotTakenNoticeMock.mockReturnValue(false);
});

function renderSlots(): void {
  render(
    <MemoryRouter initialEntries={["/"]}>
      <Routes>
        <Route path="/" element={<SlotList />} />
        <Route path="/book/details" element={<div>Your details</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("SlotList", () => {
  it("[UC-001.AC1] renders the grouped day/time buttons", async () => {
    bffGetMock.mockResolvedValue({
      days: [
        {
          date: "Monday 30 November",
          times: ["10:00", "10:30"],
          slots: [
            { start: "2026-11-30T09:00:00Z", end: "2026-11-30T09:30:00Z" },
            { start: "2026-11-30T09:30:00Z", end: "2026-11-30T10:00:00Z" },
          ],
        },
        {
          date: "Tuesday 1 December",
          times: ["09:30"],
          slots: [{ start: "2026-12-01T08:30:00Z", end: "2026-12-01T09:00:00Z" }],
        },
      ],
    } satisfies SlotListResponse);

    renderSlots();

    expect(await screen.findByText("Monday 30 November")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Monday 30 November, 10:00/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Monday 30 November, 10:30/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Tuesday 1 December, 09:30/ }),
    ).toBeInTheDocument();
  });

  it("[UC-001.AC1] shows a loading message while the slot list is fetched", () => {
    bffGetMock.mockImplementation(() => new Promise<SlotListResponse>(() => undefined));
    renderSlots();
    expect(screen.getByText(/Finding free times/)).toBeInTheDocument();
  });

  it("[UC-001.AC11] renders the empty state with the business phone", async () => {
    bffGetMock.mockResolvedValue({
      days: [],
      noSlots: {
        message: "There are no free times in the next 30 days.",
        businessPhone: PHONE,
      },
    } satisfies SlotListResponse);

    renderSlots();

    expect(
      await screen.findByText(
        /There are no free times in the next 30 days\. Please call 01234 567890/,
      ),
    ).toBeInTheDocument();
  });

  it("[UC-001.AC6] stores the chosen slot and opens P2", async () => {
    const user = userEvent.setup();
    bffGetMock.mockResolvedValue({
      days: [
        {
          date: "Monday 30 November",
          times: ["10:00"],
          slots: [{ start: "2026-11-30T09:00:00Z", end: "2026-11-30T09:30:00Z" }],
        },
      ],
    } satisfies SlotListResponse);

    renderSlots();

    await user.click(await screen.findByRole("button", { name: /Monday 30 November, 10:00/ }));

    expect(setSlotMock).toHaveBeenCalledWith({
      start: "2026-11-30T09:00:00Z",
      end: "2026-11-30T09:30:00Z",
    });
    expect(await screen.findByText("Your details")).toBeInTheDocument();
  });

  it("[UC-001.AC5][EX-WEB-8] shows the slot-taken banner and still refreshes the slot list", async () => {
    takeSlotTakenNoticeMock.mockReturnValue(true);
    bffGetMock.mockResolvedValue({
      days: [
        {
          date: "Wednesday 2 December",
          times: ["10:00"],
          slots: [{ start: "2026-12-02T09:00:00Z", end: "2026-12-02T09:30:00Z" }],
        },
      ],
    } satisfies SlotListResponse);

    renderSlots();

    // EX-WEB-8 rendering a banner above the list.
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This time was just booked, please pick another.");
    // The list is still re-fetched on mount, so the taken 11:00 slot is omitted.
    expect(bffGetMock).toHaveBeenCalledWith("/slots");
    expect(await screen.findByText("Wednesday 2 December")).toBeInTheDocument();
  });

  it("[UC-001.AC5] shows no banner when the slot-taken notice has not been set", async () => {
    bffGetMock.mockResolvedValue({
      days: [
        {
          date: "Wednesday 2 December",
          times: ["10:00"],
          slots: [{ start: "2026-12-02T09:00:00Z", end: "2026-12-02T09:30:00Z" }],
        },
      ],
    } satisfies SlotListResponse);

    renderSlots();

    expect(await screen.findByText("Wednesday 2 December")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});