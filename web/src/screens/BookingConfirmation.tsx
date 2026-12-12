import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";

import { getConfirmation } from "../lib/booking";

const TITLE = "You're booked";

/**
 * P4 "You're booked" (screens.md): renders the EX-WEB-2 confirmation view
 * (date/time, reference and the "to cancel or change, please call" note) plus
 * the email the confirmation message was sent to. Reads the holder once on
 * mount (state initialiser, safe under StrictMode); a direct visit with nothing
 * stored — e.g. after a reload — returns to P1.
 */
export function BookingConfirmation(): JSX.Element {
  const navigate = useNavigate();
  const [confirmation] = useState(getConfirmation);

  useEffect(() => {
    if (confirmation === null) {
      navigate("/", { replace: true });
    }
  }, [confirmation, navigate]);

  return (
    <Box component="main">
      <Typography component="h1" variant="h4">
        {TITLE}
      </Typography>

      {confirmation !== null ? (
        <>
          <Typography component="p">{confirmation.view.dateTime}</Typography>
          <Typography component="p">Reference {confirmation.view.reference}</Typography>
          <Typography component="p">
            A confirmation email is on its way to {confirmation.email}.
          </Typography>
          <Typography component="p">{confirmation.view.cancelNote}</Typography>
        </>
      ) : null}
    </Box>
  );
}