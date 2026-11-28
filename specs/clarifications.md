# Clarifications

Answers to the architect's questions about the signed-off requirements, recorded by the znectAI
orchestrator. Append-only: an entry is never edited; a later entry may override an earlier one.
Where an answer settles requirements that contradict each other, the losing requirements are
marked `superseded` in `specs/coverage.md` with this entry's id. The next requirements version
folds these answers in.

## C-1 Is the customer's phone number required or optional on the booking form?
- Answer: The customer's phone number is optional on the booking form.
- Source: Ravi (business owner), 2026-11-28
- Clarifies: R-USE-4, R-RULE-7, R-DATA-1
- Asked on: #6 (question Q1.1)
- Why it mattered: R-USE-4 (step 3) calls the phone number optional, while R-RULE-7 and R-DATA-1 both call it required. The booking form's fields, its validation, the confirmation email and the Google Calendar event all depend on whether the phone number is mandatory.

## C-2 Are working hours, breaks and blocked dates set on a portal settings page, or only through the owner's Google Calendar?
- Answer: Working hours, breaks and blocked dates are set only through the owner's Google Calendar, not on a portal settings page.
- Source: Ravi (business owner), 2026-11-28
- Clarifies: R-HEAD-8, R-SCOPE-7, R-SCOPE-8, R-USE-25, R-USE-26, R-AC-24, R-AC-25, R-AC-26, R-DATA-2, R-SRC-2
- Asked on: #6 (question Q1.2)
- Why it mattered: R-HEAD-8, R-SCOPE-7 and R-USE-25 (all stated) say there are no working-hours or blocked-dates settings in the portal and that availability comes only from Google Calendar. But R-USE-26, R-AC-24, R-AC-25 and R-AC-26 describe a settings page that edits working hours, breaks and blocked dates (with validation of ranges and overlaps), and R-DATA-2 / R-SRC-2 list them as availability settings. R-SCOPE-8's parenthetical also lists 'working hours, blocked dates' on the settings page. The slot rules and the settings pages depend on which is true.

## C-3 When a change removes hours that already have bookings, are the existing bookings kept (the owner phones the customers) or automatically cancelled (a cancellation email is sent)?
- Answer: When a change removes hours that already have bookings, the existing bookings are automatically cancelled and a cancellation email is sent to the affected customers.
- Source: Ravi (business owner), 2026-11-28
- Clarifies: R-USE-26, R-AC-27
- Asked on: #6 (question Q1.3)
- Why it mattered: R-USE-26 says the existing bookings are kept and the owner sees a list of them so he can phone those customers. R-AC-27 says the affected appointments are automatically set to Cancelled, their reminders cancelled, and a cancellation email sent to each customer. They cannot both be true.

## C-4 When a change to the Google Calendar removes time that already has Booked appointments, should the portal automatically cancel those appointments and email each customer (as C-3 says), or should it keep them booked and only flag them to you so you can phone the customers or cancel them yourself (as the new comment on #9 asks)?
- Answer: Follow the comment: keep the affected appointments as Booked, do not auto-cancel them and do not send a cancellation email; flag them to the owner so he can phone the customers or cancel them himself.
- Source: Ravi (business owner), 2026-11-28
- Clarifies: C-3, R-USE-26, R-AC-27
- Asked on: #9 (question Q3.1)
- Why it mattered: C-3 recorded that affected appointments are automatically set to Cancelled, their reminders cancelled and a cancellation email sent to each customer; this overrode R-USE-26's 'bookings are kept, owner phones the customers' wording, and sided with R-AC-27. A comment from Ravi on #9 now asks to change UC-005 to the opposite: do not auto-cancel, flag the affected bookings so he can phone the customer or cancel them himself. Auto-cancelling and not auto-cancelling cannot both be true, so I need one decision.
