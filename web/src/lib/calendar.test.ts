// Tests for the S2 calendar helpers (`web/src/lib/calendar.ts`), written against the
// interfaces in docs/plans/issue-94.md.
//
// Covers the plan's AC1 half that lives in pure helpers: `dayKey` derives a
// "YYYY-MM-DD" day key from nothing but the slot list's `date` label and the first
// slot's UTC `start` (no new field), choosing the year (of the first slot's UTC year,
// plus or minus one) that puts the labelled month/day within one day of that slot's UTC
// date — including a 31 December label over a 1 January UTC start and a 1 January label
// over a 31 December UTC start. `dayCounts` counts `times.length` per day; `windowMonths`
// returns the first/last calendar month (0-based, mirroring the UI kit's Calendar).
import { describe, expect, it } from "vitest";

import { dayCounts, dayKey, windowMonths } from "./calendar";
import type { AvailableDay } from "./calendar";

/** A single offerable day: label (no year) + the local times and the UTC slots they stand for. */
function day(dateLabel: string, times: string[], starts: string[]): AvailableDay {
  return {
    dateLabel,
    times,
    slots: starts.map((start) => ({ start, end: start })),
  };
}

describe("dayKey", () => {
  it("AC1 builds YYYY-MM-DD from the label's month/day and the first slot's UTC year", () => {
    const d = day("Tuesday 1 December", ["09:00", "09:30"], [
      "2026-12-01T08:00:00Z",
      "2026-12-01T08:30:00Z",
    ]);
    expect(dayKey(d)).toBe("2026-12-01");
  });

  it("AC1 ignores the label's weekday and leading zero of the day number", () => {
    const d = day("Wednesday 25 December", ["11:00"], ["2026-12-25T10:00:00Z"]);
    expect(dayKey(d)).toBe("2026-12-25");
  });

  it("AC1 resolves a 31 December label over a 1 January UTC start to the previous year", () => {
    // The first slot's UTC date is 2027-01-01; year candidates are 2026/2027/2028, and
    // 2026-12-31 is the only one within one day of that slot's date.
    const d = day("Thursday 31 December", ["10:00"], ["2027-01-01T09:00:00Z"]);
    expect(dayKey(d)).toBe("2026-12-31");
  });

  it("AC1 resolves a 1 January label over a 31 December UTC start to the next year", () => {
    // The first slot's UTC date is 2026-12-31; 2027-01-01 is one day after it.
    const d = day("Friday 1 January", ["10:00"], ["2026-12-31T09:00:00Z"]);
    expect(dayKey(d)).toBe("2027-01-01");
  });
});

describe("dayCounts", () => {
  it("AC1 maps each day's key to its number of open times", () => {
    const days = [
      day("Monday 30 November", ["10:00", "10:30"], [
        "2026-11-30T09:00:00Z",
        "2026-11-30T09:30:00Z",
      ]),
      day("Tuesday 1 December", ["09:30"], ["2026-12-01T08:30:00Z"]),
    ];
    expect(dayCounts(days)).toEqual(
      new Map([
        ["2026-11-30", 2],
        ["2026-12-01", 1],
      ]),
    );
  });

  it("AC1 counts the `times` array, not the `slots` array", () => {
    // times.length (1) wins even when the (malformed) slots array is longer: the count is
    // defined as `times.length` so the dot matches the buttons a customer can click.
    const d: AvailableDay = {
      dateLabel: "Tuesday 1 December",
      times: ["09:00"],
      slots: [
        { start: "2026-12-01T08:00:00Z", end: "2026-12-01T08:30:00Z" },
        { start: "2026-12-01T08:30:00Z", end: "2026-12-01T09:00:00Z" },
      ],
    };
    expect(dayCounts([d]).get("2026-12-01")).toBe(1);
  });

  it("returns an empty map for an empty day list", () => {
    expect(dayCounts([])).toEqual(new Map());
  });
});

describe("windowMonths", () => {
  it("returns the same month for first and last when all days share a month", () => {
    const days = [
      day("Tuesday 1 December", ["09:00"], ["2026-12-01T08:00:00Z"]),
      day("Friday 25 December", ["11:00"], ["2026-12-25T10:00:00Z"]),
    ];
    expect(windowMonths(days)).toEqual({ first: { y: 2026, m: 11 }, last: { y: 2026, m: 11 } });
  });

  it("spans adjacent months when days cross a month boundary", () => {
    const days = [
      day("Monday 30 November", ["10:00"], ["2026-11-30T09:00:00Z"]),
      day("Tuesday 1 December", ["09:00"], ["2026-12-01T08:00:00Z"]),
    ];
    expect(windowMonths(days)).toEqual({ first: { y: 2026, m: 10 }, last: { y: 2026, m: 11 } });
  });

  it("spans the year boundary (0-based months, as the Calendar expects)", () => {
    const days = [
      day("Thursday 31 December", ["10:00"], ["2026-12-31T09:00:00Z"]),
      day("Friday 1 January", ["10:00"], ["2027-01-01T09:00:00Z"]),
    ];
    expect(windowMonths(days)).toEqual({ first: { y: 2026, m: 11 }, last: { y: 2027, m: 0 } });
  });
});