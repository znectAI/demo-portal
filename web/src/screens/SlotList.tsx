import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";

import { ErrorView } from "../components/ErrorView";
import { BffError, bffGet } from "../lib/bff";
import { setSlot, takeSlotTakenNotice } from "../lib/booking";

/** A single offerable slot's UTC bounds, carried from P1 to P2 (EX-WEB-1 `slots[i]`). */
interface SlotBounds {
  start: string;
  end: string;
}

/** The `/ui/api/slots` view model (EX-WEB-1 grouped days / EX-WEB-5 empty state). */
interface SlotListView {
  days: Array<{ date: string; times: string[]; slots: SlotBounds[] }>;
  noSlots?: { message: string; businessPhone: string | null };
}

const LOADING_MESSAGE = "Finding free times…";
const UNEXPECTED_MESSAGE = "Something went wrong. Please try again.";
const SLOT_TAKEN_MESSAGE = "This time was just booked, please pick another.";
const TITLE = "Book an appointment";

type ScreenState =
  | { kind: "loading" }
  | { kind: "error"; reference: string }
  | { kind: "ready"; view: SlotListView };

/** EX-WEB-5: the "no free times" message with the business phone. */
function EmptyState(props: { message: string; businessPhone: string | null }): JSX.Element {
  const { message, businessPhone } = props;
  return (
    <Typography component="p">
      {businessPhone ? `${message} Please call ${businessPhone}` : message}
    </Typography>
  );
}

/** The grouped day/time grid: a heading per day, one button per offered time. */
function SlotDays(props: {
  days: SlotListView["days"];
  onSelect: (slot: SlotBounds) => void;
}): JSX.Element {
  return (
    <>
      {props.days.map((day) => (
        <Box key={day.date} component="section">
          <Typography component="h2" variant="h6">
            {day.date}
          </Typography>
          {day.times.map((time, index) => (
            <Button
              key={time}
              variant="outlined"
              aria-label={`${day.date}, ${time}`}
              onClick={() => props.onSelect(day.slots[index])}
            >
              {time}
            </Button>
          ))}
        </Box>
      ))}
    </>
  );
}

/**
 * P1 "Pick a time" (screens.md): reads the offerable slot grid from
 * `GET /ui/api/slots` and renders the grouped day/time buttons (EX-WEB-1), the
 * loading message, the EX-WEB-5 empty state with the business phone, or the
 * generic unexpected-error view (EX-WEB-21).
 */
export function SlotList(): JSX.Element {
  const navigate = useNavigate();
  const [state, setState] = useState<ScreenState>({ kind: "loading" });

  // Consume the EX-WEB-8 "slot just taken" notice exactly once, on first mount.
  // A ref guards the impure `takeSlotTakenNotice()`, which clears the flag, from a
  // StrictMode double-render running it twice (and dropping the notice).
  const slotTakenRef = useRef<boolean | null>(null);
  if (slotTakenRef.current === null) {
    slotTakenRef.current = takeSlotTakenNotice();
  }

  function handleSelectSlot(slot: SlotBounds): void {
    setSlot(slot);
    navigate("/book/details");
  }

  useEffect(() => {
    let cancelled = false;

    bffGet<SlotListView>("/slots")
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

      {slotTakenRef.current ? (
        <Box role="alert">
          <Typography component="p">{SLOT_TAKEN_MESSAGE}</Typography>
        </Box>
      ) : null}

      {state.kind === "loading" ? (
        <Typography component="p">{LOADING_MESSAGE}</Typography>
      ) : null}

      {state.kind === "error" ? (
        <ErrorView
          error={{ kind: "unexpected", reference: state.reference, message: UNEXPECTED_MESSAGE }}
        />
      ) : null}

      {state.kind === "ready" && state.view.noSlots !== undefined ? (
        <EmptyState
          message={state.view.noSlots.message}
          businessPhone={state.view.noSlots.businessPhone}
        />
      ) : null}

      {state.kind === "ready" && state.view.noSlots === undefined ? (
        <SlotDays days={state.view.days} onSelect={handleSelectSlot} />
      ) : null}
    </Box>
  );
}