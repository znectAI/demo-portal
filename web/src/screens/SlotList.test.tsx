// Tests for the S-008/S-009 P1 slot-list screen (`web/src/screens/SlotList.tsx`),
// updated for issue #99 / CR-6 against the interfaces in docs/plans/issue-99.md.
//
// Covers UC-001.AC1's web half — the header band (title + Time step) and the month
// calendar with a dot on open days and the chosen day's times beside it, all rendered
// from `GET /ui/api/slots` whose days now carry `day` (EX-WEB-22) — UC-001.AC11's web
// half (the EX-WEB-5 empty state with the business phone), the S-009 wiring (clicking a
// time stores its UTC bounds via `setSlot` and opens P2), the EX-WEB-8 slot-taken banner,
// and the NFR-6 axe scan on a populated calendar. `bffGet` and `setSlot` are mocked at
// the module boundary.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { axe } from "jest-axe";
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
    day: string;
    date: string;
    times: string[];
    slots: Array<{ start: string; end: string }>;
  }>;
  noSlots?: { message: string; businessPhone: string | null };
}

const PHONE = "01234 567890";

/** One December with two open days, so the calendar shows both in a single month grid. */
const DAYS: SlotListResponse = {
  days: [
    {
      day: "2026-12-01",
      date: "Tuesday 1 December",
      times: ["09:00", "09:30"],
      slots: [
        { start: "2026-12-01T08:00:00Z", end: "2026-12-01T08:30:00Z" },
        { start: "2026-12-01T08:30:00Z", end: "2026-12-01T09:00:00Z" },
      ],
    },
    {
      day: "2026-12-02",
      date: "Wednesday 2 December",
      times: ["10:00"],
      slots: [{ start: "2026-12-02T09:00:00Z", end: "2026-12-02T09:30:00Z" }],
    },
  ],
};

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
  it("[UC-001.AC1] AC3 shows the header band (title + Time step) above the calendar", async () => {
    bffGetMock.mockResolvedValue(DAYS);
    renderSlots();

    const heading = await screen.findByRole("heading", { level: 1, name: "Book an appointment" });
    expect(heading).toBeInTheDocument();

    const steps = screen.getByRole("list", { name: "Booking steps" });
    const items = within(steps).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Time");
    expect(items[0]).toHaveAttribute("aria-current", "step");
  });

  it("[UC-001.AC1] AC1 renders a calendar with a dot/named button for each open day", async () => {
    bffGetMock.mockResolvedValue(DAYS);
    renderSlots();

    // Two open days: their accessible names carry the open-time count.
    expect(await screen.findByRole("button", { name: /2 times open/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /1 times open/ })).toBeInTheDocument();
    // The hint repeats the dot's meaning (never the only sign).
    expect(screen.getByText("Days with a dot have open times.")).toBeInTheDocument();
  });

  it("[UC-001.AC1] AC1 picking a day reveals that day's times beside the calendar", async () => {
    const user = userEvent.setup();
    bffGetMock.mockResolvedValue(DAYS);
    renderSlots();

    await user.click(await screen.findByRole("button", { name: /2 times open/ }));

    expect(
      screen.getByRole("button", { name: /Tuesday 1 December, 09:00/ }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Tuesday 1 December, 09:30/ }),
    ).toBeInTheDocument();
    // The other day's time is not shown until that day is chosen.
    expect(
      screen.queryByRole("button", { name: /Wednesday 2 December, 10:00/ }),
    ).not.toBeInTheDocument();
  });

  it("[UC-001.AC1] shows a loading message while the slot list is fetched", () => {
    bffGetMock.mockImplementation(() => new Promise<SlotListResponse>(() => undefined));
    renderSlots();

    expect(screen.getByText(/Finding free times/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "Book an appointment" })).toBeInTheDocument();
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

  it("[UC-001.AC6] stores the chosen slot and opens P2 when a time is picked", async () => {
    const user = userEvent.setup();
    bffGetMock.mockResolvedValue(DAYS);

    renderSlots();

    await user.click(await screen.findByRole("button", { name: /2 times open/ }));
    await user.click(screen.getByRole("button", { name: /Tuesday 1 December, 09:00/ }));

    expect(setSlotMock).toHaveBeenCalledWith({
      start: "2026-12-01T08:00:00Z",
      end: "2026-12-01T08:30:00Z",
    });
    expect(await screen.findByText("Your details")).toBeInTheDocument();
  });

  it("[UC-001.AC5][EX-WEB-8] shows the slot-taken banner and still refreshes the slot list", async () => {
    takeSlotTakenNoticeMock.mockReturnValue(true);
    bffGetMock.mockResolvedValue(DAYS);

    renderSlots();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("This time was just booked, please pick another.");
    expect(bffGetMock).toHaveBeenCalledWith("/slots");
    expect(await screen.findByRole("button", { name: /2 times open/ })).toBeInTheDocument();
  });

  it("[UC-001.AC5] shows no banner when the slot-taken notice has not been set", async () => {
    bffGetMock.mockResolvedValue(DAYS);

    renderSlots();

    expect(await screen.findByRole("button", { name: /2 times open/ })).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("[NFR-6] AC9 a populated calendar passes the axe scan", async () => {
    bffGetMock.mockResolvedValue(DAYS);
    const { container } = render(
      <MemoryRouter initialEntries={["/"]}>
        <SlotList />
      </MemoryRouter>,
    );

    await screen.findByRole("button", { name: /2 times open/ });
    expect(await axe(container)).toHaveNoViolations();
  });
});