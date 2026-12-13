import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import { HeaderBand } from "../components/booking/HeaderBand";
import { getConfirmation } from "../lib/booking";

const TITLE = "You're booked";

/**
 * P4 "You're booked" (screens.md): renders the EX-WEB-2 confirmation view
 * (date/time, reference and the "to cancel or change, please call" note) plus
 * the email the confirmation message was sent to, in a done card under the
 * header band. Reads the holder once on mount (state initialiser, safe under
 * StrictMode); a direct visit with nothing stored — e.g. after a reload —
 * returns to P1.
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
    <div className="bk-page">
      <div className="bk-container">
        <HeaderBand title={TITLE} />

        {confirmation !== null ? (
          <main className="bk-card bk-main">
            <section className="bk-section bk-done" aria-live="polite">
              <p className="bk-done__when">{confirmation.view.dateTime}</p>
              <p className="bk-muted">
                Reference <span className="bk-ref">{confirmation.view.reference}</span>
              </p>
              <p className="bk-muted">
                A confirmation email is on its way to {confirmation.email}.
              </p>
              <p className="bk-notice">{confirmation.view.cancelNote}</p>
            </section>
          </main>
        ) : null}
      </div>
    </div>
  );
}