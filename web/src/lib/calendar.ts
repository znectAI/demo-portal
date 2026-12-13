/**
 * Calendar helpers for P1 "Pick a time" (issue #94): turn the slot list the API
 * already returns into day keys and month bounds. No new field is needed — a day
 * key is the label's month and day combined with the year (of the first slot's
 * UTC date, plus or minus one) that keeps the labelled day within one day of that
 * slot's UTC date, so days either side of 1 January land on the correct year.
 */

/** A single offerable day: the `date` label (no year) plus its local times and UTC slot bounds. */
export interface AvailableDay {
  dateLabel: string;
  times: string[];
  slots: { start: string; end: string }[];
}

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

/** Parse the label's day-of-month and 0-based month; the year is chosen separately in `dayKey`. */
function parseDateLabel(dateLabel: string): { day: number; month: number } {
  const dayMatch = dateLabel.match(/\b([0-9]{1,2})\b/);
  const day = dayMatch === null ? 0 : Number(dayMatch[1]);
  let month = -1;
  MONTH_NAMES.forEach((name, index) => {
    if (dateLabel.toLowerCase().includes(name.toLowerCase())) {
      month = index;
    }
  });
  return { day, month };
}

function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

/**
 * The "YYYY-MM-DD" key for a day. The three candidate years are the first slot's
 * UTC year plus or minus one; the one whose month/day lands closest to the first
 * slot's UTC date wins (always within one day for the adjacent-years cases the
 * API can produce).
 */
export function dayKey(day: AvailableDay): string {
  const { day: dayOfMonth, month } = parseDateLabel(day.dateLabel);
  const start = new Date(day.slots[0].start);
  const startDay = Date.UTC(start.getUTCFullYear(), start.getUTCMonth(), start.getUTCDate());

  let bestYear = start.getUTCFullYear();
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const year of [start.getUTCFullYear() - 1, start.getUTCFullYear(), start.getUTCFullYear() + 1]) {
    const distance = Math.abs(Date.UTC(year, month, dayOfMonth) - startDay);
    if (distance < bestDistance) {
      bestDistance = distance;
      bestYear = year;
    }
  }

  return `${bestYear}-${pad(month + 1)}-${pad(dayOfMonth)}`;
}

/** Map each day's `dayKey` to the number of open times (the dot's count). */
export function dayCounts(days: AvailableDay[]): Map<string, number> {
  const counts = new Map<string, number>();
  for (const day of days) {
    counts.set(dayKey(day), day.times.length);
  }
  return counts;
}

/** The first and last calendar month (0-based) the offered days span. */
export function windowMonths(days: AvailableDay[]): {
  first: { y: number; m: number };
  last: { y: number; m: number };
} {
  if (days.length === 0) {
    const now = new Date();
    const fallback = { y: now.getUTCFullYear(), m: now.getUTCMonth() };
    return { first: fallback, last: fallback };
  }

  const months = days.map((day) => {
    const key = dayKey(day);
    return { y: Number(key.slice(0, 4)), m: Number(key.slice(5, 7)) - 1 };
  });

  const first = months.reduce((a, b) => (b.y < a.y || (b.y === a.y && b.m < a.m) ? b : a));
  const last = months.reduce((a, b) => (b.y > a.y || (b.y === a.y && b.m > a.m) ? b : a));
  return { first, last };
}