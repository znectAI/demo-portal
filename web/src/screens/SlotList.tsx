import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";

import { Calendar } from "../components/booking/Calendar";
import { HeaderBand } from "../components/booking/HeaderBand";
import { ErrorView } from "../components/ErrorView";
import { BffError, bffGet } from "../lib/bff";
import { setSlot, takeSlotTakenNotice } from "../lib/booking";
import { dayCounts, dayKey, windowMonths } from "../lib/calendar";
import type { AvailableDay } from "../lib/calendar";

/** A single offerable slot's UTC bounds, carried from P1 to P2 (EX-WEB-22 `slots[i]`). */
interface SlotBounds {
  start: string;
  end: string;
}

/** The `/ui/api/slots` view model (EX-WEB-22 grouped days / EX-WEB-5 empty state). */
interface SlotListView {
  days: Array<{ day: string; date: string; times: string[]; slots: SlotBounds[] }>;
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
    <p className="bk-notice">
      {businessPhone ? `${message} Please call ${businessPhone}` : message}
    </p>
  );
}

/** Add a month offset to a 0-based { y, m } month (offsets stay within the window). */
function addMonths(month: { y: number; m: number }, offset: number): { y: number; m: number } {
  const index = month.y * 12 + month.m + offset;
  return { y: Math.floor(index / 12), m: index - Math.floor(index / 12) * 12 };
}

/**
 * The P1 picker: the month calendar beside the chosen day's time buttons. A day
 * shows its dots/counts in the calendar; picking a day selects it and reveals its
 * times (EX-WEB-22), and picking a time hands its UTC bounds to `onSelectSlot`.
 */
function Picker(props: {
  days: SlotListView["days"];
  onSelectSlot: (slot: SlotBounds) => void;
}): JSX.Element {
  const { days, onSelectSlot } = props;

  const available = useMemo<AvailableDay[]>(
    () => days.map((day) => ({ day: day.day, dateLabel: day.date, times: day.times, slots: day.slots })),
    [days],
  );
  const counts = useMemo(() => dayCounts(available), [available]);
  const window = useMemo(() => windowMonths(available), [available]);
  const dayByKey = useMemo(() => {
    const map = new Map<string, SlotListView["days"][number]>();
    for (const day of days) {
      map.set(dayKey({ day: day.day, dateLabel: day.date, times: day.times, slots: day.slots }), day);
    }
    return map;
  }, [days]);

  const [monthOffset, setMonthOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);

  const totalMonths = window.last.y * 12 + window.last.m - (window.first.y * 12 + window.first.m) + 1;
  const viewMonth = addMonths(window.first, monthOffset);
  const selectedDay = selected === null ? null : (dayByKey.get(selected) ?? null);

  return (
    <div className="bk-picker">
      <Calendar
        year={viewMonth.y}
        month={viewMonth.m}
        counts={counts}
        selected={selected}
        canPrev={monthOffset > 0}
        canNext={monthOffset < totalMonths - 1}
        onPrev={() => setMonthOffset((offset) => offset - 1)}
        onNext={() => setMonthOffset((offset) => offset + 1)}
        onSelect={setSelected}
      />
      <div className="bk-picker__times">
        {selectedDay === null ? (
          <p className="bk-muted">Choose a day to see its times.</p>
        ) : (
          <>
            <h2 className="bk-picker__day">{selectedDay.date}</h2>
            <div className="bk-slots">
              {selectedDay.times.map((time, index) => (
                <button
                  key={time}
                  type="button"
                  className="bk-slot"
                  aria-label={`${selectedDay.date}, ${time}`}
                  onClick={() => onSelectSlot(selectedDay.slots[index])}
                >
                  {time}
                </button>
              ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

/**
 * P1 "Pick a time" (screens.md): reads the offerable slot grid from
 * `GET /ui/api/slots` and renders the header band, the month calendar with a dot on
 * open days and the chosen day's time buttons (EX-WEB-22), the loading message, the
 * EX-WEB-5 empty state with the business phone, or the generic unexpected-error view
 * (EX-WEB-21).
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
    <div className="bk-page">
      <div className="bk-container">
        <HeaderBand title={TITLE} step="time" />

        <div className="bk-layout">
          <main className="bk-card bk-main">
            {slotTakenRef.current ? (
              <div className="bk-banner" role="alert">
                {SLOT_TAKEN_MESSAGE}
              </div>
            ) : null}

            {state.kind === "loading" ? (
              <p className="bk-muted" aria-live="polite">
                {LOADING_MESSAGE}
              </p>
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
              <Picker days={state.view.days} onSelectSlot={handleSelectSlot} />
            ) : null}
          </main>
        </div>
      </div>
    </div>
  );
}