import { Link } from "react-router-dom";
import { useSearchParams } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

const TITLE = "Google Calendar";
const CONNECTED_MESSAGE = "Google Calendar connected.";
const DENIED_MESSAGE = "You did not connect Google Calendar.";
const FAILURE_MESSAGE = "Something went wrong connecting Google Calendar. Please try again.";

/**
 * The `/owner/google/callback?result=…` completion page (P-ADR-008, S-024): the interlude
 * between two visits to O2. `result=connected` shows the `role="status"` success notice,
 * `result=denied` the `role="alert"` denial, and any other or missing value the generic
 * failure. Every state keeps an `<h1>` (the screens.md route test) and a "Back to settings"
 * link to `/owner`.
 */
export function GoogleCallback(): JSX.Element {
  const [searchParams] = useSearchParams();
  const result = searchParams.get("result");

  let notice: JSX.Element;
  if (result === "connected") {
    notice = (
      <Typography component="p" role="status">
        {CONNECTED_MESSAGE}
      </Typography>
    );
  } else if (result === "denied") {
    notice = (
      <Box role="alert">
        <Typography component="p">{DENIED_MESSAGE}</Typography>
      </Box>
    );
  } else {
    notice = <Typography component="p">{FAILURE_MESSAGE}</Typography>;
  }

  return (
    <Box component="main">
      <Typography component="h1" variant="h4">
        {TITLE}
      </Typography>

      {notice}

      <Link to="/owner">Back to settings</Link>
    </Box>
  );
}