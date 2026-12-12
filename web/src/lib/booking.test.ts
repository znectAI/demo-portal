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
  clearSlot,
  getConfirmation,
  getDetails,
  getSlot,
  setConfirmation,
  setDetails,
  setSlot,
  setSlotTakenNotice,
  takeSlotTakenNotice,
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

// The S-026 S1 additions: the post-confirm holder (P4), the narrower `clearSlot` used by
// the EX-WEB-8 retry path (drop the slot, keep the details), and the once-only slot-taken
// notice consumed by P1 on its next mount. Interfaces from docs/plans/issue-70.md.
describe("confirmation and slot-taken notice (S-026 S1)", () => {
  const CONFIRMATION = {
    reference: "APT-0001",
    dateTime: "Tuesday 1 December, 09:00",
    cancelNote: "To cancel or change, please call 01234 567890",
  };

  it("getConfirmation returns null before a booking has been confirmed", () => {
    expect(getConfirmation()).toBeNull();
  });

  it("setConfirmation stores the view with the email and getConfirmation returns them", () => {
    setConfirmation(CONFIRMATION, "customer@example.com");
    expect(getConfirmation()).toEqual({
      view: CONFIRMATION,
      email: "customer@example.com",
    });
  });

  it("clearSlot clears only the slot and keeps the entered details", () => {
    setSlot(SLOT);
    setDetails(DETAILS);

    clearSlot();

    expect(getSlot()).toBeNull();
    expect(getDetails()).toEqual(DETAILS);
  });

  it("takeSlotTakenNotice returns false before the notice has been set", () => {
    expect(takeSlotTakenNotice()).toBe(false);
  });

  it("takeSlotTakenNotice returns the flag once and clears it", () => {
    setSlotTakenNotice();

    expect(takeSlotTakenNotice()).toBe(true);
    expect(takeSlotTakenNotice()).toBe(false);
  });

  it("clearBooking also clears the confirmation and the slot-taken notice", () => {
    setSlot(SLOT);
    setDetails(DETAILS);
    setConfirmation(CONFIRMATION, "customer@example.com");
    setSlotTakenNotice();

    clearBooking();

    expect(getSlot()).toBeNull();
    expect(getDetails()).toBeNull();
    expect(getConfirmation()).toBeNull();
    expect(takeSlotTakenNotice()).toBe(false);
  });
});