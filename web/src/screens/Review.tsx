import { useEffect, useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";

import { ErrorView } from "../components/ErrorView";
import { getCaptchaToken, resetCaptcha, Turnstile } from "../components/Turnstile";
import { BffError, bffGet, bffPost } from "../lib/bff";
import {
  clearBooking,
  clearSlot,
  getDetails,
  getSlot,
  setConfirmation,
  setSlotTakenNotice,
} from "../lib/booking";
import type { BookingDetails, ConfirmationView } from "../lib/booking";

/** The `/ui/api/booking-form` view model (EX-WEB-7), read for the slot label and reminders. */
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

const TITLE = "Check and confirm";
const LOADING_MESSAGE = "Loading your details…";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";
// EX-WEB-9: only a ``kind: "limitReached"`` 422 renders the email-limit message, and it is the
// backend's own message (it carries the business phone). A kind-less 422 shows the problem
// title (e.g. "This time is no longer available."); with no title it is an unexpected error.
const SUBMITTING_LABEL = "Booking…";

type ScreenState =
  | { kind: "loading" }
  | { kind: "ready"; view: BookingFormView }
  | { kind: "error"; reference: string };

/** A failed Confirm: the EX-WEB-9 limit, EX-WEB-6 field errors, or the EX-WEB-21 unexpected view. */
type SubmitError =
  | { kind: "limit"; reference: string; message: string }
  | { kind: "fields"; fieldErrors: Record<string, string> }
  | { kind: "unexpected"; reference: string };

function SummaryRow(props: { label: string; value: string }): JSX.Element {
  return (
    <Box>
      <Typography component="dt">{props.label}</Typography>
      <Typography component="dd">{props.value}</Typography>
    </Box>
  );
}

/** The read-only P3 summary: slot label, entered details and the chosen reminder. */
function ReviewSummary(props: { view: BookingFormView; details: BookingDetails }): JSX.Element {
  const { view, details } = props;
  const reminderLabel =
    view.reminderOptions.find((option) => option.value === details.reminder)?.label ??
    details.reminder;
  const phone = details.phone === "" ? "—" : details.phone;
  const note = details.note === "" ? "—" : details.note;

  return (
    <>
      <Typography component="p">{view.slotLabel}</Typography>
      <Box component="dl">
        <SummaryRow label="Name" value={details.name} />
        <SummaryRow label="Email" value={details.email} />
        <SummaryRow label="Phone" value={phone} />
        <SummaryRow label="Note" value={note} />
        <SummaryRow label="Reminder" value={reminderLabel} />
      </Box>
      <Link component={RouterLink} to="/book/details" underline="hover">
        Edit details
      </Link>
    </>
  );
}

/**
 * P3 "Check and confirm" (screens.md): shows the chosen slot and the entered
 * details for a last check, renders the Turnstile widget, and on Confirm posts
 * the EX-WEB-3 command (with the `captchaToken`) to `/ui/api/bookings`. The 201
 * carries the EX-WEB-2 confirmation to P4; a 409 slot-taken clears the slot,
 * flags the notice and returns to P1 (details kept); a 422 whose `error.kind` is
 * `limitReached` shows the backend EX-WEB-9 limit message (with the business
 * phone), a 422 with `fieldErrors` shows EX-WEB-6, a 422 with neither falls back
 * to the EX-WEB-9 limit message, and `5xx`/network failures are the generic
 * EX-WEB-21 view.
 */
export function Review(): JSX.Element {
  const navigate = useNavigate();
  const [slot] = useState(getSlot);
  const [details] = useState(getDetails);
  const [state, setState] = useState<ScreenState>({ kind: "loading" });
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<SubmitError | null>(null);

  useEffect(() => {
    // No chosen slot or no entered details means the visitor skipped a step (e.g. a reload).
    if (slot === null || details === null) {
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
        setState({
          kind: "error",
          reference: error instanceof BffError ? error.reference : "",
        });
      });

    return () => {
      cancelled = true;
    };
  }, [navigate, slot, details]);

  const view = state.kind === "ready" ? state.view : null;

  async function handleConfirm(): Promise<void> {
    if (slot === null || details === null) return;

    setSubmitting(true);
    setSubmitError(null);
    try {
      const response = await bffPost<{ confirmation: ConfirmationView }>("/bookings", {
        name: details.name,
        email: details.email,
        phone: details.phone,
        note: details.note,
        reminder: details.reminder,
        slot: slot.start,
        captchaToken: getCaptchaToken(),
      });

      clearBooking();
      setConfirmation(response.confirmation, details.email);
      navigate("/book/done");
    } catch (error) {
      if (error instanceof BffError) {
        if (error.status === 409) {
          clearSlot();
          setSlotTakenNotice();
          resetCaptcha();
          navigate("/");
        } else if (error.status === 422) {
          if (error.kind === "limitReached") {
            setSubmitError({
              kind: "limit",
              reference: error.reference,
              message: error.message,
            });
          } else if (Object.keys(error.fieldErrors).length > 0) {
            setSubmitError({ kind: "fields", fieldErrors: error.fieldErrors });
          } else if (error.title !== undefined) {
            // A kind-less 422 (e.g. "This time is no longer available."): show the backend's title,
            // never the email-limit message, which only a `limitReached` kind may produce.
            setSubmitError({ kind: "limit", reference: error.reference, message: error.title });
          } else {
            setSubmitError({ kind: "unexpected", reference: error.reference });
          }
        } else {
          setSubmitError({ kind: "unexpected", reference: error.reference });
        }
      } else {
        setSubmitError({ kind: "unexpected", reference: "" });
      }
      setSubmitting(false);
    }
  }

  return (
    <Box component="main">
      <Typography component="h1" variant="h4">
        {TITLE}
      </Typography>

      {state.kind === "loading" ? <Typography component="p">{LOADING_MESSAGE}</Typography> : null}

      {state.kind === "error" ? (
        <ErrorView
          error={{ kind: "unexpected", reference: state.reference, message: UNEXPECTED_MESSAGE }}
        />
      ) : null}

      {slot !== null && details !== null && view !== null ? (
        <>
          <ReviewSummary view={view} details={details} />
          <Turnstile />

          {submitError?.kind === "limit" ? (
            <Box role="alert">
              <Typography component="p">{submitError.message}</Typography>
              {submitError.reference === "" ? null : (
                <Typography component="code">{submitError.reference}</Typography>
              )}
            </Box>
          ) : null}

          {submitError?.kind === "fields" ? (
            <Box role="alert">
              {Object.entries(submitError.fieldErrors).map(([field, message]) => (
                <Typography component="p" key={field}>
                  {message}
                </Typography>
              ))}
            </Box>
          ) : null}

          {submitError?.kind === "unexpected" ? (
            <ErrorView
              error={{
                kind: "unexpected",
                reference: submitError.reference,
                message: UNEXPECTED_MESSAGE,
              }}
            />
          ) : null}

          <Button type="button" variant="contained" onClick={handleConfirm} disabled={submitting}>
            {submitting ? SUBMITTING_LABEL : "Confirm"}
          </Button>
        </>
      ) : null}
    </Box>
  );
}