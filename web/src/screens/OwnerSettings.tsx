import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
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

const TITLE = "Settings";
const LOADING_MESSAGE = "Loading your settings…";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";
const SAVED_MESSAGE = "Settings saved.";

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
 * O2 "Settings" (screens.md): loads the EX-WEB-16 view from `GET /ui/api/settings` and
 * edits slot length, business time zone (a select until first saved, then read-only)
 * and the business phone. Save posts all five EX-WEB-17 fields — carrying the address
 * and notification email from the view — and shows the EX-WEB-6 field errors or the
 * saved notice. Load failures show the generic EX-WEB-21 unexpected-error view.
 */
export function OwnerSettings(): JSX.Element {
  const [state, setState] = useState<ScreenState>({ kind: "loading" });
  const [slotLengthMinutes, setSlotLengthMinutes] = useState(30);
  const [timeZone, setTimeZone] = useState("");
  const [businessPhone, setBusinessPhone] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [saved, setSaved] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    let cancelled = false;

    bffGet<SettingsView>("/settings")
      .then((view) => {
        if (cancelled) return;
        setState({ kind: "ready", view });
        setSlotLengthMinutes(view.settings.slotLengthMinutes);
        setTimeZone(view.settings.timeZone);
        setBusinessPhone(view.settings.businessPhone);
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
    const view = state.view;

    setSaved(false);
    setFieldErrors({});
    setSubmitting(true);
    try {
      const updated = await bffPost<SettingsView>("/settings", {
        timeZone,
        slotLengthMinutes,
        businessPhone,
        businessAddress: view.settings.businessAddress,
        notificationEmail: view.settings.notificationEmail,
      });
      setState({ kind: "ready", view: updated });
      setSlotLengthMinutes(updated.settings.slotLengthMinutes);
      setTimeZone(updated.settings.timeZone);
      setBusinessPhone(updated.settings.businessPhone);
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
      ) : null}
    </Box>
  );
}
