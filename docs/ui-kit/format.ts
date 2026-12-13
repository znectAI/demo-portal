import type { ReminderOption } from './types';

/** Dates are handled as YYYY-MM-DD strings, with UTC arithmetic, so the
 *  viewer's own time zone never shifts a day. */

export function todayIn(timeZone: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone, year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date());
}

export function parseDate(date: string): { y: number; m: number; d: number } {
  const [y, m, d] = date.split('-').map(Number);
  return { y, m: m - 1, d };
}

export function toDate(y: number, m: number, d: number): string {
  const dt = new Date(Date.UTC(y, m, d));
  return dt.toISOString().slice(0, 10);
}

export function addDays(date: string, n: number): string {
  const { y, m, d } = parseDate(date);
  return toDate(y, m, d + n);
}

export function formatDateLong(date: string): string {
  const { y, m, d } = parseDate(date);
  return new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', weekday: 'long', month: 'long', day: 'numeric' }).format(new Date(Date.UTC(y, m, d)));
}

export function formatMonth(y: number, m: number): string {
  return new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'long', year: 'numeric' }).format(new Date(Date.UTC(y, m, 1)));
}

export function formatTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-US', { timeZone, hour: 'numeric', minute: '2-digit' }).format(new Date(iso));
}

export function formatRange(start: string, end: string, timeZone: string): string {
  return `${formatTime(start, timeZone)} – ${formatTime(end, timeZone)}`;
}

export const reminderOptions: { value: ReminderOption; label: string }[] = [
  { value: '15m', label: '15 min before' },
  { value: '1h', label: '1 hour before' },
  { value: '24h', label: '24 hours before' },
  { value: 'none', label: 'No reminder' },
];

export function reminderSummary(r: ReminderOption): string {
  if (r === 'none') return 'None';
  return `Email, ${reminderOptions.find((o) => o.value === r)!.label}`;
}

export function telHref(phone: string): string {
  return `tel:${phone.replace(/[^\d+]/g, '')}`;
}
