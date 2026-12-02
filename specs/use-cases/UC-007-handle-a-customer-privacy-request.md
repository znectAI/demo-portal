# UC-007 Handle a customer's privacy request

Status: Draft · Patterns: P1, P2

Requirements: R-SEC-2, R-ROLE-2, R-SEC-1, R-DATA-4

## Goal

A customer can find out what the portal keeps about them, and the owner can answer a customer's request to see or delete their data, as the business's privacy law requires (R-SEC-2).

## Actors

Customer (anonymous, reads the privacy notice). Business owner (single administrator, handles the request).

## Trigger

A customer opens the privacy notice from the booking form, or asks the business (by phone or email) to see or delete their data.

## Preconditions

The owner is logged in to the settings pages (UC-004) to search, download or delete. The privacy notice needs no login.

## Main flow

1. The booking form links to the privacy notice; the notice says what is kept, why, for how long, and how to ask for access or deletion.
2. A customer asks the owner for their data or for its deletion.
3. The owner opens the privacy requests page and searches by the customer's email address.
4. The portal lists every appointment held for that email, past and upcoming, with its details.
5. For an access request, the owner downloads the customer's data as a file and sends it to the customer.
6. For a deletion request, the owner presses Delete, confirms, and the customer's personal data is removed.
7. The owner answers within 30 days, or sooner if the national law requires it.

## Alternative and error flows

- **No match:** the search finds no appointment for that email and says so.
- **Upcoming appointment:** deletion is refused while the customer has an upcoming Booked appointment; the owner cancels it first by deleting the event in Google Calendar (UC-006), then deletes the data.

## Data

The appointments held for the email address (R-DATA-4: customer details live only on the appointment), and the email log entries sent to that address.

## Rules

- **R-SEC-2** Customer data is processed only to deliver the appointment, never for marketing; access and deletion requests are handled from the settings page by searching by email, within 30 days.
- Only the logged-in owner sees customer data (R-ROLE-2, R-SEC-1).

## Acceptance criteria

- **UC-007.AC1** Given the booking form, a "Privacy notice" link is shown with the customer's details, and it opens a page, without login, that says the data is used only to deliver the appointment and never for marketing, that appointments are anonymised after 12 months, and how to ask the business (its phone and address) for access or deletion.
- **UC-007.AC2** Given three appointments for customer@example.com (one past, one upcoming, one cancelled) and appointments for other customers, when the logged-in owner searches for "Customer@Example.com" on the privacy requests page, exactly those three are listed with date and time, status, name, phone and note, and no other customer's data is shown; a search with no match says no appointments were found.
- **UC-007.AC3** Given the search above, when the owner presses Download, a CSV file is returned holding every stored field of those appointments (reference, date and time, status, name, email, phone, note, reminder choice, created time).
- **UC-007.AC4** Given an email with no upcoming Booked appointment, when the owner presses Delete and confirms, every appointment for that email has its name, email, phone and note anonymised as in the 12-month retention job, the email-log entries to that address are deleted, and a new search finds nothing; given an upcoming Booked appointment for that email, the deletion is refused with a message to cancel it in Google Calendar first, and nothing is changed.
- **UC-007.AC5** Given the owner searches, downloads or deletes, the action is written to the audit log with the owner, the time, the action and the number of appointments, but not the customer's email address.

## Non-functional

A request is answered within 30 days (R-SEC-2). The page is for the owner only and follows the settings pages' login and session rules (UC-004).

## Assumptions

- **Assumption (Claude Code, CR-2; accepted by Ravi 2026-12-02) — what deletion removes:** the appointment rows are anonymised, not deleted, so the daily-update counts stay right; the email-log rows to that address are deleted. The events already in the owner's Google Calendar are the owner's own record and are not changed by the portal; the owner deletes them by hand if the law requires it.
- **Assumption (Claude Code, CR-2) — the audit trail:** R-SEC-6 names logins and settings changes; privacy actions are added so a deletion of customer data is attributable. The customer's email is not written to the audit log, so the trail does not keep what was deleted.
- **Assumption (Claude Code, CR-2) — the notice text:** the privacy notice is a fixed page in the portal; its wording, and the name of the national law, come from the business before launch (R-SEC-2 says the law is still to be named).
