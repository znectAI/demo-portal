// Tests for the S-008 P1 slot-list screen (`web/src/screens/SlotList.tsx`), written
// against the interfaces in docs/plans/issue-40.md.
//
// Covers UC-001.AC1's web half — the grouped day/time buttons rendered from `GET /ui/api/slots`
// (each button's accessible name is "<date>, HH:MM") and the loading message — and
// UC-001.AC11's web half — the EX-WEB-5 empty state with the business phone. The `bffGet`
// function is mocked at the module boundary so the tests exercise only the screen's contract.
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { bffGet } from "../lib/bff";
import { SlotList } from "./SlotList";

vi.mock("../lib/bff", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/bff")>();
  return { ...actual, bffGet: vi.fn() };
});

const bffGetMock = vi.mocked(bffGet);

/** The `/ui/api/slots` view model the screen reads through `bffGet`. */
interface SlotListResponse {
  days: Array<{ date: string; times: string[] }>;
  noSlots?: { message: string; businessPhone: string | null };
}

const PHONE = "01234 567890";

beforeEach(() => {
  bffGetMock.mockReset();
});

function renderSlots(): void {
  render(
    <MemoryRouter>
      <SlotList />
    </MemoryRouter>,
  );
}

describe("SlotList", () => {
  it("[UC-001.AC1] renders the grouped day/time buttons", async () => {
    bffGetMock.mockResolvedValue({
      days: [
        { date: "Monday 30 November", times: ["10:00", "10:30"] },
        { date: "Tuesday 1 December", times: ["09:30"] },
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
});