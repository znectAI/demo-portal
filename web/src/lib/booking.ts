/**
 * In-memory browser state for a booking in progress (S-009, P1 → P2 → P3).
 *
 * This holder lives only until a reload: the chosen slot and the entered
 * details are kept between screens and wiped together by `clearBooking`. It is
 * deliberately module-level and local — nothing here is sent to the BFF before
 * the customer confirms on P3, so a reload drops the choice and returns the
 * visitor to P1 ("no chosen slot → back to P1").
 */

/** The chosen slot's UTC bounds, carried from P1 (EX-WEB-22 `slots[i]`). */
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

/** The P4 confirmation view carried back from EX-WEB-2's `confirmation`. */
export interface ConfirmationView {
  reference: string;
  dateTime: string;
  cancelNote: string;
}

/** A confirmed booking: the P4 view plus the email the confirmation was sent to. */
export type ConfirmedBooking = { view: ConfirmationView; email: string };

let slot: BookingSlot | null = null;
let details: BookingDetails | null = null;
let confirmation: ConfirmedBooking | null = null;
let slotTakenNotice = false;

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

/** Store the P4 confirmation view and the email the confirmation was sent to. */
export function setConfirmation(view: ConfirmationView, email: string): void {
  confirmation = { view, email };
}

/** Return the stored confirmation, or `null` before one has been confirmed. */
export function getConfirmation(): ConfirmedBooking | null {
  return confirmation;
}

/** Clear only the chosen slot, keeping the entered details (EX-WEB-8 retry path). */
export function clearSlot(): void {
  slot = null;
}

/** Flag that the chosen slot was just taken, for P1 to show on its next mount. */
export function setSlotTakenNotice(): void {
  slotTakenNotice = true;
}

/** Return whether the slot-taken notice is set, then clear it (consume once). */
export function takeSlotTakenNotice(): boolean {
  const notice = slotTakenNotice;
  slotTakenNotice = false;
  return notice;
}

/**
 * Wipe the slot, details, confirmation and slot-taken notice (a reload, or a
 * completed booking).
 */
export function clearBooking(): void {
  slot = null;
  details = null;
  confirmation = null;
  slotTakenNotice = false;
}
