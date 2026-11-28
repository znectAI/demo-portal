# UC-005 Maintain availability

Status: Draft · Patterns: P1, P4

Requirements: R-USE-22, R-USE-23, R-USE-24, R-USE-25, R-USE-26, R-USE-27, R-USE-28, R-ROLE-2, R-RULE-3

## Goal

The business owner controls when customers may book, so customers are only offered times the owner can really serve and there are no double bookings with his private or phone-booked appointments.

## Actors

Business owner (single administrator).

## Trigger

A change of working hours, a holiday or a day off.

## Preconditions

The owner has connected his Google Calendar (UC-004). The portal reads his calendar's busy times.

## Main flow

1. The owner marks the times he is unavailable (non-working time, breaks, days off) as busy events in his Google Calendar.
2. The portal reads the calendar and offers only the free slots.
3. Changes in Google Calendar show up in the portal's slots.

Clarified: C-2 — there is no portal settings page for working hours, breaks or blocked dates; the owner sets them only in Google Calendar.

## Alternative and error flows

- **A change removes booked time:** when a change to the calendar removes time that already has Booked appointments, the portal does not cancel them. It flags the affected Booked appointments to the owner — a list with each customer's name, phone and email — so he can phone the customers or cancel the appointments himself. Clarified on #9: this reverses C-3 and overrides R-AC-27.

## Data

The owner's busy times in Google Calendar, the slot length, and the resulting free slots. There are no separate working-hours, break or blocked-date settings in the portal (C-2).

## Rules

- **R-RULE-3** A slot is offered only if it lies within the owner's working hours, is not on a blocked date, is not already booked in the portal, and does not overlap a busy event in Google Calendar. Under C-2, the working hours and blocked dates are expressed in Google Calendar as busy events.
- **R-USE-26** When a change to the calendar removes time that already has Booked appointments, the appointments are kept (not auto-cancelled) and flagged to the owner — a list with each customer's name, phone and email — so he can phone each customer or cancel the appointments himself. Clarified on #9, reversing C-3 and overriding R-AC-27; the settings-page validation in the rest of R-USE-26 was removed by C-2.

## Acceptance criteria

> R-AC-24 through R-AC-26 described a portal settings page for working hours, breaks and blocked dates; C-2 says that page does not exist. R-AC-27 described automatic cancellation when a change removes booked time; on #9 the owner reversed that answer. Those criteria are superseded and retired:

- **UC-005.AC1** Removed — superseded by C-2 (was R-AC-24: changing working hours on a settings page).
- **UC-005.AC2** Removed — superseded by C-2 (was R-AC-25: breaks and blocked dates on a settings page).
- **UC-005.AC3** Removed — superseded by C-2 (was R-AC-26: validating hour ranges on a settings page).
- **UC-005.AC4** Removed — superseded on #9, which reverses C-3 (was R-AC-27: automatic cancellation of the affected bookings).
- **UC-005.AC5** Given 2 Booked appointments on Friday afternoon, when the owner blocks that Friday in Google Calendar so the time is no longer available, neither appointment is cancelled; the portal flags both to the owner as a list showing each customer's name, phone and email, so he can phone the customers or cancel the appointments himself.

## Non-functional

Changes in Google Calendar show up in the portal's slots promptly. The timeliness of reading the calendar is the design's concern (gate 2).

## Assumptions

None.
