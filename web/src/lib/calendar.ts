/**
 * Calendar helpers for P1 "Pick a time" (issue #94): turn the slot list the API
 * returns into day keys and month bounds. A day's identity is its business-local
 * `day` (`YYYY-MM-DD`, EX-WEB-22 / CR-6), carried by the API as data — the P1
 * calendar never parses the `date` label or guesses a year from slot instants.
 */

/** A single offerable day: its `day` (YYYY-MM-DD) plus the label (no year), local times and UTC slot bounds. */
export interface AvailableDay {
  day: string;
  dateLabel: string;
  times: string[];
  slots: { start: string; end: string }[];
}

/** The "YYYY-MM-DD" key for a day — its own `day`, unchanged. */
export function dayKey(day: AvailableDay): string {
  return day.day;
}

/** Map each day's `day` key to the number of open times (the dot's count). */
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
    const key = day.day;
    return { y: Number(key.slice(0, 4)), m: Number(key.slice(5, 7)) - 1 };
  });

  const first = months.reduce((a, b) => (b.y < a.y || (b.y === a.y && b.m < a.m) ? b : a));
  const last = months.reduce((a, b) => (b.y > a.y || (b.y === a.y && b.m > a.m) ? b : a));
  return { first, last };
}