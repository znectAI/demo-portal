// Tests for the S-009 in-memory booking holder (`web/src/lib/booking.ts`), written
// against the interfaces in docs/plans/issue-43.md (S3).
//
// The holder is module-level browser memory that lives only until a reload: the chosen
// slot (`setSlot`/`getSlot`) and the entered details (`setDetails`/`getDetails`) are kept
// between P1 → P2 → P3 and wiped together by `clearBooking`. Nothing here is sent to the
// server before Confirm, so the tests exercise the public getter/setter contract only.
import { beforeEach, describe, expect, it } from "vitest";

import {
  clearBooking,
  getDetails,
  getSlot,
  setDetails,
  setSlot,
} from "./booking";

const SLOT = { start: "2026-12-01T08:00:00Z", end: "2026-12-01T08:30:00Z" };
const DETAILS = {
  name: "A. Customer",
  email: "customer@example.com",
  phone: "",
  note: "",
  reminder: "15_min",
};

beforeEach(() => {
  clearBooking();
});

describe("booking", () => {
  it("getSlot returns null before a slot is chosen", () => {
    expect(getSlot()).toBeNull();
  });

  it("setSlot stores the chosen slot and getSlot returns it", () => {
    setSlot(SLOT);
    expect(getSlot()).toEqual(SLOT);
  });

  it("getDetails returns null before details are entered", () => {
    expect(getDetails()).toBeNull();
  });

  it("setDetails stores the entered details and getDetails returns them", () => {
    setDetails(DETAILS);
    expect(getDetails()).toEqual(DETAILS);
  });

  it("clearBooking wipes both the slot and the details", () => {
    setSlot(SLOT);
    setDetails(DETAILS);

    clearBooking();

    expect(getSlot()).toBeNull();
    expect(getDetails()).toBeNull();
  });

  it("clearing resets to an empty state a later booking can reuse", () => {
    setSlot(SLOT);
    clearBooking();
    setSlot({ start: "2026-12-02T09:00:00Z", end: "2026-12-02T09:30:00Z" });

    expect(getSlot()).toEqual({
      start: "2026-12-02T09:00:00Z",
      end: "2026-12-02T09:30:00Z",
    });
    expect(getDetails()).toBeNull();
  });
});