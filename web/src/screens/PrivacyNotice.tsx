import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";

import { ErrorView } from "../components/ErrorView";
import { BffError, bffGet } from "../lib/bff";

/** The `/ui/api/privacy` view model (EX-WEB-12). */
interface PrivacyNoticeView {
  contact: { phone: string; address: string };
  retentionMonths: number;
}

const TITLE = "Privacy notice";
const LOADING_MESSAGE = "Loading…";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";

type ScreenState =
  | { kind: "loading" }
  | { kind: "error"; reference: string }
  | { kind: "ready"; view: PrivacyNoticeView };

/**
 * P5 "Privacy notice" (screens.md, UC-007.AC1): an anonymous, public page that reads
 * the EX-WEB-12 view and renders the three notice facts — details used only to deliver
 * the appointment and never for marketing, appointments anonymised after the retention
 * months, and how to contact the business (phone + address). The one-`<h1>` contract
 * holds in every state; a failed fetch shows the EX-WEB-21 generic error.
 */
export function PrivacyNotice(): JSX.Element {
  const navigate = useNavigate();
  const [state, setState] = useState<ScreenState>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;

    bffGet<PrivacyNoticeView>("/privacy")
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
  }, []);

  return (
    <Box component="main">
      <Typography component="h1" variant="h4">
        {TITLE}
      </Typography>

      <Button onClick={() => navigate(-1)}>‹ Back</Button>

      {state.kind === "loading" ? <Typography component="p">{LOADING_MESSAGE}</Typography> : null}

      {state.kind === "error" ? (
        <ErrorView
          error={{ kind: "unexpected", reference: state.reference, message: UNEXPECTED_MESSAGE }}
        />
      ) : null}

      {state.kind === "ready" ? (
        <>
          <Typography component="p">
            We use your details only to deliver your appointment, and never for marketing.
          </Typography>
          <Typography component="p">
            Appointments are anonymised after {state.view.retentionMonths} months.
          </Typography>
          <Typography component="p">
            To see or delete your data, call {state.view.contact.phone} or write to{" "}
            {state.view.contact.address}.
          </Typography>
        </>
      ) : null}
    </Box>
  );
}