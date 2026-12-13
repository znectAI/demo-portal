/**
 * The P1 month calendar (issue #94): a grid of day buttons between the month
 * prev/next controls, a dot on days that have open times, and a visible hint
 * that repeats the dot's meaning. Every control is a real `<button>`, days
 * without open times are disabled, and each day's accessible name says
 * "<day>, <n> times open" or "<day>, no times" (AC2, NFR-6).
 */

const MONTH_NAMES = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

const WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"] as const;

function pad(value: number): string {
  return value < 10 ? `0${value}` : String(value);
}

interface CalendarProps {
  year: number;
  month: number; // 0-based (December === 11), mirroring the UI kit
  counts: Map<string, number>;
  selected: string | null;
  canPrev: boolean;
  canNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  onSelect: (d: string) => void;
}

export function Calendar(props: CalendarProps): JSX.Element {
  const { year, month, counts, selected, canPrev, canNext, onPrev, onNext, onSelect } = props;

  const monthName = MONTH_NAMES[month];
  const daysInMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  // Monday-first offset: Dec 2026 starts on a Tuesday, so one blank precedes day 1.
  const leadingBlanks = (new Date(Date.UTC(year, month, 1)).getUTCDay() + 6) % 7;

  const cells: JSX.Element[] = [];
  for (let blank = 0; blank < leadingBlanks; blank += 1) {
    cells.push(<span key={`blank-${blank}`} className="bk-cal__day" aria-hidden="true" />);
  }
  for (let day = 1; day <= daysInMonth; day += 1) {
    const key = `${year}-${pad(month + 1)}-${pad(day)}`;
    const count = counts.get(key) ?? 0;
    const hasTimes = count > 0;
    const className = [
      "bk-cal__day",
      hasTimes ? "has-slots" : "",
      key === selected ? "is-selected" : "",
    ]
      .filter(Boolean)
      .join(" ");
    cells.push(
      <button
        key={key}
        type="button"
        className={className}
        aria-label={
          hasTimes ? `${day} ${monthName}, ${count} times open` : `${day} ${monthName}, no times`
        }
        disabled={!hasTimes}
        onClick={() => onSelect(key)}
      >
        <span className="bk-cal__daynum">{day}</span>
        <span className="bk-cal__dot" aria-hidden="true" />
      </button>,
    );
  }

  return (
    <div className="bk-cal">
      <div className="bk-cal__head">
        <button
          type="button"
          className="bk-iconbtn"
          aria-label="Previous month"
          onClick={onPrev}
          disabled={!canPrev}
        >
          ‹
        </button>
        <h2 className="bk-cal__month">
          {monthName} {year}
        </h2>
        <button
          type="button"
          className="bk-iconbtn"
          aria-label="Next month"
          onClick={onNext}
          disabled={!canNext}
        >
          ›
        </button>
      </div>
      <div className="bk-cal__grid">
        {WEEKDAYS.map((weekday) => (
          <span key={weekday} className="bk-cal__dow">
            {weekday}
          </span>
        ))}
        {cells}
      </div>
      <p className="bk-hint">Days with a dot have open times.</p>
    </div>
  );
}