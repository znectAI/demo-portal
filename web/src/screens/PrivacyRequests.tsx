import { useState } from "react";
import type { FormEvent } from "react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import { ErrorView } from "../components/ErrorView";
import { BffError } from "../lib/bff";
import {
  deletePrivacy,
  exportPrivacy,
  searchPrivacy,
  type PrivacySearchView,
} from "../lib/privacy";

const TITLE = "Privacy requests";
const NO_MATCH_MESSAGE = "No appointments found for that email.";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";

type ScreenState =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "error"; reference: string }
  | { kind: "ready"; view: PrivacySearchView };

/**
 * O3 "Privacy requests" (screens.md, UC-007.AC2/AC3/AC4): search a customer's
 * appointments by email, show each one's date/time, status, name, phone and note (or
 * the no-match message), download them as CSV (EX-WEB-19), and delete them behind a
 * confirmation step — refused (no Delete button) while an upcoming Booked appointment
 * remains, with the EX-WEB-20 notice rendered on success.
 */
export function PrivacyRequests(): JSX.Element {
  const [email, setEmail] = useState("");
  const [state, setState] = useState<ScreenState>({ kind: "idle" });
  const [confirming, setConfirming] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice(null);
    setActionError(null);
    setConfirming(false);
    const value = email.trim();
    if (value === "") return;

    setState({ kind: "loading" });
    try {
      const view = await searchPrivacy(value);
      setState({ kind: "ready", view });
    } catch (error) {
      setState({
        kind: "error",
        reference: error instanceof BffError ? error.reference : "",
      });
    }
  }

  async function handleDownload() {
    if (state.kind !== "ready") return;
    setActionError(null);
    try {
      await exportPrivacy(state.view.email);
    } catch (error) {
      setActionError(
        error instanceof BffError && error.title ? error.title : UNEXPECTED_MESSAGE,
      );
    }
  }

  async function handleConfirmDelete() {
    if (state.kind !== "ready") return;
    setActionError(null);
    setSubmitting(true);
    try {
      const result = await deletePrivacy(state.view.email);
      setNotice(result.notice);
      setConfirming(false);
    } catch (error) {
      setActionError(
        error instanceof BffError && error.title ? error.title : UNEXPECTED_MESSAGE,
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

      <Box component="form" onSubmit={handleSearch} noValidate>
        <Box>
          <TextField
            id="privacy-email"
            label="Email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </Box>
        <Button type="submit" variant="contained" disabled={state.kind === "loading"}>
          Search
        </Button>
      </Box>

      {state.kind === "loading" ? <Typography component="p">Searching…</Typography> : null}

      {state.kind === "error" ? (
        <ErrorView
          error={{ kind: "unexpected", reference: state.reference, message: UNEXPECTED_MESSAGE }}
        />
      ) : null}

      {actionError ? (
        <Box role="alert">
          <Typography component="p">{actionError}</Typography>
        </Box>
      ) : null}

      {state.kind === "ready" && state.view.count === 0 ? (
        <Typography component="p">{NO_MATCH_MESSAGE}</Typography>
      ) : null}

      {state.kind === "ready" && state.view.count > 0 ? (
        <>
          {state.view.appointments.map((appointment) => (
            <Box key={appointment.reference} component="section">
              <Typography component="h2" variant="h6">
                {appointment.reference}
              </Typography>
              <Typography component="p">{appointment.dateTime}</Typography>
              <Typography component="p">{appointment.status}</Typography>
              <Typography component="p">{appointment.name}</Typography>
              {appointment.phone ? <Typography component="p">{appointment.phone}</Typography> : null}
              {appointment.note ? <Typography component="p">{appointment.note}</Typography> : null}
            </Box>
          ))}

          {state.view.canDelete ? (
            confirming ? (
              <Box>
                <Typography component="p">
                  Delete every appointment for {state.view.email}? This cannot be undone.
                </Typography>
                <Button
                  variant="contained"
                  color="error"
                  onClick={handleConfirmDelete}
                  disabled={submitting}
                >
                  Confirm delete
                </Button>
                <Button onClick={() => setConfirming(false)}>Cancel</Button>
              </Box>
            ) : (
              <Button
                variant="contained"
                color="error"
                onClick={() => setConfirming(true)}
              >
                Delete
              </Button>
            )
          ) : (
            <Typography component="p" role="alert">
              {state.view.deleteBlockedReason}
            </Typography>
          )}

          <Button variant="outlined" onClick={handleDownload}>
            Download
          </Button>
        </>
      ) : null}

      {notice ? (
        <Typography component="p" role="status">
          {notice}
        </Typography>
      ) : null}
    </Box>
  );
}