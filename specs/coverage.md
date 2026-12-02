# Coverage of requirements requirements-v1

| Requirement | Where | Note |
|---|---|---|
| R-GOAL-1 | context | |
| R-GOAL-2 | context | |
| R-GOAL-3 | context | |
| R-HEAD-1 | context | |
| R-HEAD-2 | context | |
| R-HEAD-3 | context | |
| R-HEAD-4 | context | |
| R-HEAD-5 | context | |
| R-HEAD-6 | context | |
| R-HEAD-7 | context | |
| R-HEAD-8 | context | |
| R-HEAD-9 | context | |
| R-SCOPE-1 | context | |
| R-SCOPE-2 | context | |
| R-SCOPE-3 | context | |
| R-SCOPE-4 | out of scope | online payment is out of scope |
| R-SCOPE-5 | out of scope | customer accounts are out of scope |
| R-SCOPE-6 | out of scope | cancelling or rescheduling in the portal is out of scope |
| R-SCOPE-7 | context | C-2 confirms: working hours and blocked dates come from Google Calendar, not the portal |
| R-SCOPE-8 | context | C-2: the settings page is first priority, but it holds the slot length and calendar connection — working hours and blocked dates come from Google Calendar |
| R-SCOPE-9 | out of scope | SMS/WhatsApp reminders are out of scope (email only) |
| R-SCOPE-10 | out of scope | several staff, rooms or service types are out of scope |
| R-SCOPE-11 | out of scope | two-way sync: calendar-created events are not imported as bookings |
| R-ROLE-1 | UC-001, UC-002 | |
| R-ROLE-2 | UC-003, UC-004, UC-005, UC-007 | |
| R-USE-1 | UC-001 | |
| R-USE-2 | UC-001 | |
| R-USE-3 | UC-001 | |
| R-USE-4 | UC-001 | |
| R-USE-5 | UC-001 | |
| R-USE-6 | UC-001 | |
| R-USE-7 | UC-001 | |
| R-USE-8 | UC-002 | |
| R-USE-9 | UC-002 | |
| R-USE-10 | UC-002 | |
| R-USE-11 | UC-002 | |
| R-USE-12 | UC-002 | |
| R-USE-13 | UC-002 | |
| R-USE-14 | UC-002 | |
| R-USE-15 | UC-003 | |
| R-USE-16 | UC-003 | |
| R-USE-17 | UC-003 | |
| R-USE-18 | UC-003 | |
| R-USE-19 | UC-003 | |
| R-USE-20 | UC-003 | |
| R-USE-21 | UC-003 | |
| R-USE-22 | UC-004, UC-005 | |
| R-USE-23 | UC-004, UC-005 | |
| R-USE-24 | UC-004, UC-005 | |
| R-USE-25 | UC-004, UC-005 | |
| R-USE-26 | UC-005 | C-4 keeps removed-time bookings Booked and flags them to the owner; C-2 moved hour-range validation to Google Calendar |
| R-USE-27 | UC-005 | |
| R-USE-28 | UC-005 | |
| R-RULE-1 | UC-001, UC-002 | |
| R-RULE-2 | UC-001, UC-004 | |
| R-RULE-3 | UC-001, UC-005 | |
| R-RULE-4 | UC-001 | |
| R-RULE-5 | UC-001 | |
| R-RULE-6 | UC-001, UC-002 | |
| R-RULE-7 | superseded | C-1: the phone number is optional, not required |
| R-RULE-8 | UC-001 | |
| R-RULE-9 | UC-001, UC-004 | |
| R-RULE-10 | UC-002, UC-006 | |
| R-RULE-11 | UC-003 | |
| R-DATA-1 | superseded | C-1: the phone number is optional, not required |
| R-DATA-2 | superseded | C-2: working hours, breaks and blocked dates live in Google Calendar, not the portal; the settings page keeps only time zone, slot length and business contact details |
| R-DATA-3 | model/EmailLog, persistence/email_log | |
| R-DATA-4 | model/Appointment | |
| R-DATA-5 | model/Appointment | no money or payment fields |
| R-INT-1 | consumers/google-calendar | |
| R-INT-2 | consumers/google-calendar | |
| R-INT-3 | consumers/google-calendar | |
| R-INT-4 | consumers/google-calendar | |
| R-INT-5 | consumers/google-calendar | |
| R-INT-6 | consumers/google-calendar | |
| R-INT-7 | consumers/google-calendar | |
| R-INT-8 | consumers/email-service | |
| R-INT-9 | consumers/email-service | |
| R-INT-10 | consumers/email-service | |
| R-INT-11 | consumers/email-service | |
| R-INT-12 | consumers/email-service | |
| R-INT-13 | consumers/email-service | |
| R-INT-14 | consumers/email-service | |
| R-SRC-1 | model/Appointment, persistence/appointments | |
| R-SRC-2 | superseded | C-2: working hours, breaks and blocked dates are not entered on the settings page; it holds only time zone, slot length and business contact details |
| R-SRC-3 | model/EmailLog, persistence/email_log | |
| R-SRC-4 | consumers/google-calendar | |
| R-SRC-5 | model/OwnerAccount, model/GoogleConnection | |
| R-SRC-6 | model/Appointment, persistence/appointments, consumers/web-ui | |
| R-NFR-1 | NFR-1 | |
| R-NFR-2 | NFR-2 | |
| R-NFR-3 | NFR-3 | |
| R-NFR-4 | NFR-4 | |
| R-NFR-5 | NFR-5 | |
| R-NFR-6 | NFR-6 | |
| R-NFR-7 | NFR-7 | |
| R-SEC-1 | ADR-001 | |
| R-SEC-2 | UC-007 | CR-2: the privacy notice and the owner's search, export and deletion by email are UC-007; ADR-002 keeps the decision |
| R-SEC-3 | ADR-001 | |
| R-SEC-4 | NFR-8 | |
| R-SEC-5 | NFR-9 | |
| R-SEC-6 | ADR-002 | |
| R-CON-1 | ADR-003 | |
| R-CON-2 | ADR-003 | |
| R-CON-3 | ADR-003 | |
| R-CON-4 | ADR-003 | |
| R-CON-5 | ADR-003 | |
| R-AC-1 | UC-001 | UC-001.AC1 |
| R-AC-2 | UC-001 | UC-001.AC2 |
| R-AC-3 | UC-001 | UC-001.AC3 |
| R-AC-4 | UC-001 | UC-001.AC4 |
| R-AC-5 | UC-001 | UC-001.AC5 |
| R-AC-6 | UC-001 | UC-001.AC6 |
| R-AC-7 | UC-001 | UC-001.AC7 |
| R-AC-8 | UC-001 | UC-001.AC8 |
| R-AC-9 | UC-001 | UC-001.AC9 |
| R-AC-10 | UC-001 | UC-001.AC10 |
| R-AC-11 | UC-001 | UC-001.AC11 |
| R-AC-12 | UC-006 | UC-006.AC1 |
| R-AC-13 | UC-001 | UC-001.AC12 |
| R-AC-14 | UC-001 | UC-001.AC13 |
| R-AC-15 | UC-002 | UC-002.AC1 |
| R-AC-16 | UC-002 | UC-002.AC2 |
| R-AC-17 | UC-002 | UC-002.AC3 |
| R-AC-18 | UC-002 | UC-002.AC4 |
| R-AC-19 | UC-002 | UC-002.AC5 |
| R-AC-20 | UC-003 | UC-003.AC1 |
| R-AC-21 | UC-003 | UC-003.AC2 |
| R-AC-22 | UC-003 | UC-003.AC3 |
| R-AC-23 | UC-004 | UC-004.AC1 |
| R-AC-24 | superseded | C-2: working hours are set in Google Calendar, not on a settings page |
| R-AC-25 | superseded | C-2: breaks and blocked dates are set in Google Calendar, not on a settings page |
| R-AC-26 | superseded | C-2: hour ranges are set in Google Calendar, so there is no settings page to validate them |
| R-AC-27 | superseded | C-4: a calendar change that removes booked time keeps the appointments Booked and flags them to the owner instead of auto-cancelling and emailing |
| R-AC-28 | UC-004 | UC-004.AC2 |
| R-TEST-1 | testing.md | |
| R-TEST-2 | testing.md | |
| R-TEST-3 | testing.md | |
| R-TEST-4 | testing.md | |
| R-TEST-5 | testing.md | |
| R-TEST-6 | testing.md | |
| R-TEST-7 | testing.md | |