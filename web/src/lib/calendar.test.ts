// Tests for the S2 calendar helpers (`web/src/lib/calendar.ts`), written against the
// interfaces in docs/plans/issue-99.md (CR-6).
//
// Covers the plan's AC1 half that lives in pure helpers: `AvailableDay.day` is the API's
// `YYYY-MM-DD`, `dayKey` returns it unchanged (no label parsing, no year guess),
// `dayCounts` counts `times.length` per `day`, and `windowMonths` returns the first/last
// calendar month (0-based, mirroring the UI kit's Calendar) parsed from `day`.
import { describe, expect, it } from "vitest";

import { dayCounts, dayKey, windowMonths } from "./calendar";
import type { AvailableDay } from "./calendar";

/** A single offerable day: its `day` (`YYYY-MM-DD`) plus a label, local times and UTC slots. */
function aDay(day: string, dateLabel: string, times: string[], starts: string[]): AvailableDay {
  return {
    day,
    dateLabel,
    times,
    slots: starts.map((start) => ({ start, end: start })),
  };
}

describe("dayKey", () => {
  it("[UC-001.AC1] returns the day's own YYYY-MM-DD `day` unchanged", () => {
    const d = aDay("2026-12-01", "Tuesday 1 December", ["09:00", "09:30"], [
      "2026-12-01T08:00:00Z",
      "2026-12-01T08:30:00Z",
    ]);
    expect(dayKey(d)).toBe("2026-12-01");
  });

  it("[UC-001.AC1] ignores the label and slots entirely (no parsing, no year guess)", () => {
    // A label and slot instants that would have confused the old label parser still yield
    // `day` verbatim: the year now travels as data instead of being read from either.
    const d = aDay("2027-01-01", "Thursday 31 December", ["10:00"], ["2027-01-01T09:00:00Z"]);
    expect(dayKey(d)).toBe("2027-01-01");
  });

  it("[UC-001.AC1] carries year-boundary days through untouched", () => {
    // 31 December over a 1 January slot start, and 1 January over a 31 December slot start:
    // no ±1-year guess — `day` is whatever the API said.
    expect(
      dayKey(aDay("2026-12-31", "Thursday 31 December", ["10:00"], ["2027-01-01T09:00:00Z"])),
    ).toBe("2026-12-31");
    expect(
      dayKey(aDay("2027-01-01", "Friday 1 January", ["10:00"], ["2026-12-31T09:00:00Z"])),
    ).toBe("2027-01-01");
  });
});

describe("dayCounts", () => {
  it("[UC-001.AC1] maps each day's `day` to its number of open times", () => {
    const days = [
      aDay("2026-11-30", "Monday 30 November", ["10:00", "10:30"], [
        "2026-11-30T09:00:00Z",
        "2026-11-30T09:30:00Z",
      ]),
      aDay("2026-12-01", "Tuesday 1 December", ["09:30"], ["2026-12-01T08:30:00Z"]),
    ];
    expect(dayCounts(days)).toEqual(
      new Map([
        ["2026-11-30", 2],
        ["2026-12-01", 1],
      ]),
    );
  });

  it("[UC-001.AC1] keys by `day`, not by the label", () => {
    // Two view entries with different labels but the same `day` collapse to one key.
    const days = [
      aDay("2026-12-01", "Tuesday 1 December", ["09:00"], ["2026-12-01T08:00:00Z"]),
      aDay("2026-12-01", "1 December", ["09:30"], ["2026-12-01T08:30:00Z"]),
    ];
    expect(dayCounts(days)).toEqual(new Map([["2026-12-01", 1]]));
  });

  it("[UC-001.AC1] counts the `times` array, not the `slots` array", () => {
    // times.length (1) wins even when the (malformed) slots array is longer: the count is
    // defined as `times.length` so the dot matches the buttons a customer can click.
    const d: AvailableDay = {
      day: "2026-12-01",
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
      aDay("2026-12-01", "Tuesday 1 December", ["09:00"], ["2026-12-01T08:00:00Z"]),
      aDay("2026-12-25", "Friday 25 December", ["11:00"], ["2026-12-25T10:00:00Z"]),
    ];
    expect(windowMonths(days)).toEqual({ first: { y: 2026, m: 11 }, last: { y: 2026, m: 11 } });
  });

  it("spans adjacent months when days cross a month boundary", () => {
    const days = [
      aDay("2026-11-30", "Monday 30 November", ["10:00"], ["2026-11-30T09:00:00Z"]),
      aDay("2026-12-01", "Tuesday 1 December", ["09:00"], ["2026-12-01T08:00:00Z"]),
    ];
    expect(windowMonths(days)).toEqual({ first: { y: 2026, m: 10 }, last: { y: 2026, m: 11 } });
  });

  it("spans the year boundary parsed from `day` (0-based months, as the Calendar expects)", () => {
    const days = [
      aDay("2026-12-31", "Thursday 31 December", ["10:00"], ["2026-12-31T09:00:00Z"]),
      aDay("2027-01-01", "Friday 1 January", ["10:00"], ["2027-01-01T09:00:00Z"]),
    ];
    expect(windowMonths(days)).toEqual({ first: { y: 2026, m: 11 }, last: { y: 2027, m: 0 } });
  });
});