import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import FormControl from "@mui/material/FormControl";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormLabel from "@mui/material/FormLabel";
import Link from "@mui/material/Link";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import TextField from "@mui/material/TextField";

import { HeaderBand } from "../components/booking/HeaderBand";
import { SummaryCard } from "../components/booking/SummaryCard";
import { ErrorView } from "../components/ErrorView";
import { BffError, bffGet } from "../lib/bff";
import { getDetails, getSlot, setDetails } from "../lib/booking";

/** The `/ui/api/booking-form` view model (EX-WEB-7). */
interface ReminderOption {
  value: string;
  label: string;
  default: boolean;
}

interface BookingFormView {
  slot: string;
  slotLabel: string;
  noteMaxLength: number;
  reminderOptions: ReminderOption[];
  privacyNoticeUrl: string;
}

/** EX-WEB-6's exact field messages (identical to `app/mapping/web_ui.py`). */
const NAME_MESSAGE = "Enter a name of 2 to 100 characters.";
const EMAIL_MESSAGE = "Enter a valid email address, like name@example.com.";
const NOTE_MESSAGE = "Keep the note to 500 characters or fewer.";

const TITLE = "Your details";
const LOADING_MESSAGE = "Loading your details…";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";

/** Fallback EX-WEB-7 values for the rare BFF-field-error render (no view fetched). */
const DEFAULT_REMINDER_OPTIONS: ReminderOption[] = [
  { value: "15_min", label: "15 minutes before", default: true },
  { value: "1_hour", label: "1 hour before", default: false },
  { value: "24_hours", label: "24 hours before", default: false },
  { value: "none", label: "No reminder", default: false },
];

type Values = { name: string; email: string; phone: string; note: string };

type ScreenState =
  | { kind: "loading" }
  | { kind: "ready"; view: BookingFormView }
  | { kind: "error"; reference: string; fieldErrors: Record<string, string> };

/**
 * The HTML5 `type="email"` grammar, approximated: a local part, a single `@`,
 * and a dotted domain (which is what the browser's `type="email"` accepts in
 * practice). jsdom does not implement the DOM validity API, so the check lives
 * here rather than in `input.validity`.
 */
function isValidEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value);
}

/**
 * P2 "Your details" (screens.md): renders the EX-WEB-7 form for the chosen
 * slot, validates name/email/note on Continue with EX-WEB-6's exact messages
 * (aria-invalid + aria-describedby, focus on the first error), stores the
 * entered details in browser memory, and only then navigates to P3. Nothing is
 * saved or sent to the server from this screen.
 */
export function BookingDetails(): JSX.Element {
  const navigate = useNavigate();
  const slot = getSlot();
  const savedDetails = getDetails();

  const [state, setState] = useState<ScreenState>({ kind: "loading" });
  const [values, setValues] = useState<Values>(() => ({
    name: savedDetails?.name ?? "",
    email: savedDetails?.email ?? "",
    phone: savedDetails?.phone ?? "",
    note: savedDetails?.note ?? "",
  }));
  const [reminder, setReminder] = useState(() => savedDetails?.reminder ?? "");
  const [clientErrors, setClientErrors] = useState<Record<string, string>>({});

  const nameRef = useRef<HTMLInputElement>(null);
  const emailRef = useRef<HTMLInputElement>(null);
  const noteRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    // No chosen slot means the visitor skipped P1 (e.g. a reload): send them back.
    if (slot === null) {
      navigate("/", { replace: true });
      return;
    }

    let cancelled = false;
    const path = `/booking-form?start=${encodeURIComponent(slot.start)}&end=${encodeURIComponent(
      slot.end,
    )}`;

    bffGet<BookingFormView>(path)
      .then((view) => {
        if (!cancelled) setState({ kind: "ready", view });
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        const fieldErrors = error instanceof BffError ? error.fieldErrors : {};
        setState({
          kind: "error",
          reference: error instanceof BffError ? error.reference : "",
          fieldErrors,
        });
      });

    return () => {
      cancelled = true;
    };
  }, [navigate, slot]);

  const view = state.kind === "ready" ? state.view : null;
  const noteMaxLength = view?.noteMaxLength ?? 500;
  const reminderOptions = view?.reminderOptions ?? DEFAULT_REMINDER_OPTIONS;
  const defaultReminder = reminderOptions.find((option) => option.default)?.value ?? "";
  const effectiveReminder = reminder === "" ? defaultReminder : reminder;
  const reminderLabel = reminderOptions.find((option) => option.value === effectiveReminder)?.label ?? "";
  const fieldErrors = state.kind === "error" ? state.fieldErrors : clientErrors;
  const isFieldErrorState =
    state.kind === "error" && Object.keys(state.fieldErrors).length > 0;
  const showForm = state.kind === "ready" || isFieldErrorState;

  function setValue<Key extends keyof Values>(key: Key, value: Values[Key]): void {
    setValues((current) => ({ ...current, [key]: value }));
  }

  function focusFirstError(errors: Record<string, string>): void {
    if (errors.name) {
      nameRef.current?.focus();
    } else if (errors.email) {
      emailRef.current?.focus();
    } else if (errors.note) {
      noteRef.current?.focus();
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>): void {
    event.preventDefault();

    const name = values.name.trim();
    const errors: Record<string, string> = {};
    if (name.length < 2 || name.length > 100) {
      errors.name = NAME_MESSAGE;
    }
    if (!values.email || !isValidEmail(values.email)) {
      errors.email = EMAIL_MESSAGE;
    }
    if (values.note.length > noteMaxLength) {
      errors.note = NOTE_MESSAGE;
    }

    setClientErrors(errors);
    if (Object.keys(errors).length > 0) {
      focusFirstError(errors);
      return;
    }

    setDetails({
      name,
      email: values.email,
      phone: values.phone,
      note: values.note,
      reminder: effectiveReminder,
    });
    navigate("/book/review");
  }

  return (
    <div className="bk-page">
      <div className="bk-container">
        <HeaderBand title={TITLE} step="details" />

        <div className="bk-layout">
          <main className="bk-card bk-main">
            {state.kind === "loading" ? (
              <p className="bk-muted" aria-live="polite">
                {LOADING_MESSAGE}
              </p>
            ) : null}

            {state.kind === "error" && !isFieldErrorState ? (
              <ErrorView
                error={{
                  kind: "unexpected",
                  reference: state.reference,
                  message: UNEXPECTED_MESSAGE,
                }}
              />
            ) : null}

            {slot !== null && showForm ? (
              <>
                <Link href="/" underline="hover">
                  ‹ Change time
                </Link>

                <Box component="form" onSubmit={handleSubmit} noValidate className="bk-form">
                  <Box className="bk-form__row">
                    <TextField
                      id="booking-name"
                      inputRef={nameRef}
                      label="Name"
                      value={values.name}
                      onChange={(event) => setValue("name", event.target.value)}
                      error={fieldErrors.name !== undefined}
                      helperText={fieldErrors.name ?? undefined}
                      fullWidth
                      required
                    />
                    <TextField
                      id="booking-email"
                      inputRef={emailRef}
                      label="Email"
                      type="email"
                      autoComplete="email"
                      value={values.email}
                      onChange={(event) => setValue("email", event.target.value)}
                      error={fieldErrors.email !== undefined}
                      helperText={fieldErrors.email ?? undefined}
                      fullWidth
                      required
                    />
                  </Box>
                  <TextField
                    id="booking-phone"
                    label="Phone (optional)"
                    type="tel"
                    autoComplete="tel"
                    value={values.phone}
                    onChange={(event) => setValue("phone", event.target.value)}
                  />
                  <Box className="bk-field">
                    <TextField
                      id="booking-note"
                      inputRef={noteRef}
                      label="Note (optional)"
                      multiline
                      inputProps={{ maxLength: noteMaxLength }}
                      value={values.note}
                      onChange={(event) => setValue("note", event.target.value)}
                      error={fieldErrors.note !== undefined}
                      helperText={fieldErrors.note ?? undefined}
                    />
                    <span className="bk-count">
                      {values.note.length} / {noteMaxLength}
                    </span>
                  </Box>

                  <FormControl>
                    <FormLabel id="booking-reminder-label">Reminder</FormLabel>
                    <RadioGroup
                      aria-labelledby="booking-reminder-label"
                      value={effectiveReminder}
                      onChange={(event) => setReminder(event.target.value)}
                    >
                      {reminderOptions.map((option) => (
                        <FormControlLabel
                          key={option.value}
                          value={option.value}
                          control={<Radio />}
                          label={option.label}
                        />
                      ))}
                    </RadioGroup>
                  </FormControl>

                  <p className="bk-muted">
                    We use your details only for this appointment.{" "}
                    <Link href={view?.privacyNoticeUrl ?? "/privacy"} underline="hover">
                      Privacy notice
                    </Link>
                  </p>

                  <Button type="submit" variant="contained">
                    Continue
                  </Button>
                </Box>
              </>
            ) : null}
          </main>

          {slot !== null && showForm ? (
            <aside className="bk-aside">
              <SummaryCard slotLabel={view?.slotLabel ?? ""} reminderLabel={reminderLabel} />
            </aside>
          ) : null}
        </div>
      </div>
    </div>
  );
}
