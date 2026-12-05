/**
 * In-memory browser state for a booking in progress (S-009, P1 → P2 → P3).
 *
 * This holder lives only until a reload: the chosen slot and the entered
 * details are kept between screens and wiped together by `clearBooking`. It is
 * deliberately module-level and local — nothing here is sent to the BFF before
 * the customer confirms on P3, so a reload drops the choice and returns the
 * visitor to P1 ("no chosen slot → back to P1").
 */

/** The chosen slot's UTC bounds, carried from P1 (EX-WEB-1 `slots[i]`). */
export interface BookingSlot {
  start: string;
  end: string;
}

/** The customer's P2 details, kept until P3 confirms the booking. */
export interface BookingDetails {
  name: string;
  email: string;
  phone: string;
  note: string;
  reminder: string;
}

let slot: BookingSlot | null = null;
let details: BookingDetails | null = null;

/** Store the slot chosen on P1. */
export function setSlot(value: BookingSlot): void {
  slot = value;
}

/** Return the chosen slot, or `null` before one has been chosen. */
export function getSlot(): BookingSlot | null {
  return slot;
}

/** Store the details entered on P2. */
export function setDetails(value: BookingDetails): void {
  details = value;
}

/** Return the entered details, or `null` before they have been entered. */
export function getDetails(): BookingDetails | null {
  return details;
}

/** Wipe both the slot and the details (a reload, or a completed booking). */
export function clearBooking(): void {
  slot = null;
  details = null;
}
