import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Link from "@mui/material/Link";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import { ErrorView } from "../components/ErrorView";
import { BffError, bffGet, bffPost } from "../lib/bff";

/** The `/ui/api/settings` view model (EX-WEB-16). */
interface SettingsView {
  banner: { kind: string; message: string } | null;
  google: { status: string; calendar: string; action: string };
  settings: {
    timeZone: string;
    timeZoneLocked: boolean;
    slotLengthMinutes: number;
    slotLengthOptions: number[];
    businessPhone: string;
    businessAddress: string;
    notificationEmail: string;
  };
  flaggedCount: number;
}

/** EX-WEB-4: one flagged appointment in the `/ui/api/settings/flagged` list. */
interface FlaggedAppointment {
  name: string;
  phone: string;
  email: string;
  dateTime: string;
}

/** The `/ui/api/settings/flagged` view model (EX-WEB-4). */
interface FlaggedView {
  flaggedAppointments: FlaggedAppointment[];
}

const TITLE = "Settings";
const LOADING_MESSAGE = "Loading your settings…";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";
const SAVED_MESSAGE = "Settings saved.";
const CONNECT_PATH = "/ui/api/google-calendar/connect";
/** The owner-only guidance under the flagged list (screens.md O2 state). */
const FLAGGED_GUIDANCE =
  "Your calendar changed after these were booked. Call the customer, or delete the event to cancel.";

/** A short, stable fallback when the runtime lacks `Intl.supportedValuesOf` (Risk note). */
const FALLBACK_TIME_ZONES = [
  "Europe/Amsterdam",
  "Europe/London",
  "Europe/Paris",
  "Europe/Berlin",
  "America/New_York",
  "America/Chicago",
  "America/Los_Angeles",
  "Asia/Tokyo",
  "Australia/Sydney",
  "UTC",
];

/** The IANA zones offered by the time-zone select (EX-WEB-16 has no list spec). */
function supportedTimeZones(): string[] {
  if ("supportedValuesOf" in Intl) {
    try {
      return Intl.supportedValuesOf("timeZone");
    } catch {
      // Fall through to the curated list when the runtime reports support but throws.
    }
  }
  return FALLBACK_TIME_ZONES;
}

type ScreenState =
  | { kind: "loading" }
  | { kind: "error"; reference: string }
  | { kind: "ready"; view: SettingsView };

/**
 * O2 "Settings" (screens.md): loads the EX-WEB-16 view from `GET /ui/api/settings`, renders
 * the Google Calendar status line, Connect/Reconnect action and reconnect banner
 * (EX-WEB-16), edits slot length, business time zone (a select until first saved, then
 * read-only), business phone, and the business address + notification email (EX-WEB-17),
 * and shows the "Appointments to check" count with its empty state. Save posts all five
 * EX-WEB-17 fields and shows the EX-WEB-6 field errors or the saved notice. Load failures
 * show the generic EX-WEB-21 unexpected-error view.
 */
export function OwnerSettings(): JSX.Element {
  const [state, setState] = useState<ScreenState>({ kind: "loading" });
  const [slotLengthMinutes, setSlotLengthMinutes] = useState(30);
  const [timeZone, setTimeZone] = useState("");
  const [businessPhone, setBusinessPhone] = useState("");
  const [businessAddress, setBusinessAddress] = useState("");
  const [notificationEmail, setNotificationEmail] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [flagged, setFlagged] = useState<FlaggedView | null>(null);

  useEffect(() => {
    let cancelled = false;

    bffGet<SettingsView>("/settings")
      .then((view) => {
        if (cancelled) return;
        setState({ kind: "ready", view });
        setSlotLengthMinutes(view.settings.slotLengthMinutes);
        setTimeZone(view.settings.timeZone);
        setBusinessPhone(view.settings.businessPhone);
        setBusinessAddress(view.settings.businessAddress);
        setNotificationEmail(view.settings.notificationEmail);

        if (view.flaggedCount > 0) {
          bffGet<FlaggedView>("/settings/flagged")
            .then((flaggedView) => {
              if (!cancelled) setFlagged(flaggedView);
            })
            .catch(() => {
              // A failed flagged read leaves the count ticker; the list stays empty.
            });
        }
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
  }, []);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (state.kind !== "ready") return;

    setSaved(false);
    setFieldErrors({});
    setSubmitting(true);
    try {
      const updated = await bffPost<SettingsView>("/settings", {
        timeZone,
        slotLengthMinutes,
        businessPhone,
        businessAddress,
        notificationEmail,
      });
      setState({ kind: "ready", view: updated });
      setSlotLengthMinutes(updated.settings.slotLengthMinutes);
      setTimeZone(updated.settings.timeZone);
      setBusinessPhone(updated.settings.businessPhone);
      setBusinessAddress(updated.settings.businessAddress);
      setNotificationEmail(updated.settings.notificationEmail);
      setSaved(true);
    } catch (error) {
      const candidate = error as Partial<BffError> | null;
      setFieldErrors(
        candidate && typeof candidate.fieldErrors === "object" && candidate.fieldErrors !== null
          ? candidate.fieldErrors
          : {},
      );
    } finally {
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

      {state.kind === "ready" ? (
        <>
          {state.view.banner ? (
            <Box role="alert">
              <Typography component="p">{state.view.banner.message}</Typography>
              <Link href={CONNECT_PATH} underline="hover">
                Reconnect Google Calendar
              </Link>
            </Box>
          ) : null}

          <Box>
            <Typography component="h2" variant="h5">
              Google Calendar
            </Typography>
            <Typography component="p">
              {state.view.google.status}
              {state.view.google.calendar ? ` · ${state.view.google.calendar}` : ""}
            </Typography>
            <Link href={CONNECT_PATH} underline="hover">
              {state.view.google.action === "Reconnect" ? "Reconnect" : "Connect Google Calendar"}
            </Link>
          </Box>

          <Box component="form" onSubmit={handleSubmit} noValidate>
            <Box>
              <TextField
                id="slot-length"
                select
                label="Slot length"
                SelectProps={{ native: true }}
                value={slotLengthMinutes}
                onChange={(event) => setSlotLengthMinutes(Number(event.target.value))}
              >
                {state.view.settings.slotLengthOptions.map((minutes) => (
                  <option key={minutes} value={minutes}>
                    {minutes} minutes
                  </option>
                ))}
              </TextField>
            </Box>

            <Box>
              <TextField
                id="time-zone"
                select
                label="Time zone"
                SelectProps={{ native: true }}
                value={timeZone}
                disabled={state.view.settings.timeZoneLocked}
                onChange={(event) => setTimeZone(event.target.value)}
              >
                <option value="">Choose a time zone</option>
                {supportedTimeZones().map((zone) => (
                  <option key={zone} value={zone}>
                    {zone}
                  </option>
                ))}
              </TextField>
            </Box>

            <Box>
              <TextField
                id="business-phone"
                label="Business phone"
                value={businessPhone}
                onChange={(event) => setBusinessPhone(event.target.value)}
              />
            </Box>

            <Box>
              <TextField
                id="business-address"
                label="Address"
                value={businessAddress}
                onChange={(event) => setBusinessAddress(event.target.value)}
              />
            </Box>

            <Box>
              <TextField
                id="notification-email"
                label="Daily update and alerts to"
                type="email"
                value={notificationEmail}
                onChange={(event) => setNotificationEmail(event.target.value)}
              />
            </Box>

            {Object.keys(fieldErrors).length > 0 ? (
              <Box role="alert">
                {Object.entries(fieldErrors).map(([field, message]) => (
                  <Typography key={field} component="p">
                    {message}
                  </Typography>
                ))}
              </Box>
            ) : null}

            {saved ? (
              <Typography component="p" role="status">
                {SAVED_MESSAGE}
              </Typography>
            ) : null}

            <Button type="submit" variant="contained" disabled={submitting}>
              Save
            </Button>
          </Box>

          <Box>
            <Typography component="h2" variant="h5">
              {state.view.flaggedCount === 0
                ? "Appointments to check"
                : `Appointments to check (${state.view.flaggedCount})`}
            </Typography>
            {state.view.flaggedCount === 0 ? (
              <Typography component="p">Nothing to check.</Typography>
            ) : (
              <>
                <Box component="ul" sx={{ listStyle: "none", margin: 0, padding: 0 }}>
                  {(flagged?.flaggedAppointments ?? []).map((appointment, index) => (
                    <Box
                      component="li"
                      key={`${appointment.name}-${appointment.dateTime}-${index}`}
                    >
                      <Typography component="p">{appointment.dateTime}</Typography>
                      <Typography component="p">{appointment.name}</Typography>
                      <Typography component="p">{appointment.phone}</Typography>
                      <Typography component="p">{appointment.email}</Typography>
                    </Box>
                  ))}
                </Box>
                <Typography component="p">{FLAGGED_GUIDANCE}</Typography>
              </>
            )}
          </Box>
        </>
      ) : null}
    </Box>
  );
}