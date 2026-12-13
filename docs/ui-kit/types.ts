/** A bookable slot. Times are ISO 8601 instants (with offset or Z). */
export interface Slot {
  start: string;
  end: string;
}

/** Free slots for one calendar day in the business's time zone. */
export interface DayAvailability {
  /** YYYY-MM-DD in the business time zone. */
  date: string;
  slots: Slot[];
}

/** R-RULE-6: email reminder choices. Default 15m. */
export type ReminderOption = '15m' | '1h' | '24h' | 'none';

export interface BookingRequest {
  slotStart: string;
  name: string;
  email: string;
  phone?: string;
  note?: string;
  reminder: ReminderOption;
  captchaToken?: string;
}

export type FieldName = 'name' | 'email' | 'phone' | 'note';

export type BookingError =
  /** R-AC-5: someone else saved this slot first. */
  | 'slot_taken'
  /** R-RULE-8: this email already has 2 upcoming appointments. */
  | 'limit_reached'
  /** R-SEC-5: too many attempts from this IP. */
  | 'rate_limited'
  /** R-AC-13: CAPTCHA check failed. */
  | 'captcha_failed'
  /** R-AC-6: server-side field validation. */
  | 'validation'
  | 'unavailable';

export type BookingResult =
  | { ok: true; reference: string; start: string; end: string }
  | { ok: false; error: BookingError; fieldErrors?: Partial<Record<FieldName, string>> };

/** What the page needs from the BFF. Swap mockApi for a real client. */
export interface BookingApi {
  /** Free slots from today to today + 30 days (R-RULE-4), grouped by day. */
  getAvailability(): Promise<DayAvailability[]>;
  book(request: BookingRequest): Promise<BookingResult>;
}

export interface BusinessInfo {
  name: string;
  /** Short line beside the logo, e.g. the line of business. */
  tagline?: string;
  /** Page heading. */
  headline: string;
  intro?: string;
  phone: string;
  address?: string;
  /** IANA time zone, e.g. "America/New_York". */
  timeZone: string;
  /** R-RULE-2: slot length in minutes. */
  slotMinutes: number;
  privacyUrl: string;
  /** Shown after the length in the header, e.g. "Free consultation". */
  priceNote?: string;
  /** Logo for the dark header band. Omit to show the name as text. */
  logoSrc?: string;
  logoWidth?: number;
  logoHeight?: number;
}
