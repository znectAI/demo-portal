import { ChevronLeft, ChevronRight } from './Icons';
import { formatDateLong, formatMonth, toDate } from './format';

interface CalendarProps {
  /** Month shown: year and 0-based month. */
  year: number;
  month: number;
  /** Open-slot count per YYYY-MM-DD. Days not in the map can't be picked. */
  counts: Map<string, number>;
  selected: string | null;
  canPrev: boolean;
  canNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  onSelect: (date: string) => void;
}

const DOW = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];
const DOW_LONG = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];

export function Calendar(p: CalendarProps) {
  const firstDow = new Date(Date.UTC(p.year, p.month, 1)).getUTCDay();
  const daysIn = new Date(Date.UTC(p.year, p.month + 1, 0)).getUTCDate();
  const label = formatMonth(p.year, p.month);

  return (
    <div className="bk-cal">
      <div className="bk-cal__head">
        <button type="button" className="bk-iconbtn" aria-label="Previous month" disabled={!p.canPrev} onClick={p.onPrev}>
          <ChevronLeft />
        </button>
        <h2 className="bk-cal__month" aria-live="polite">{label}</h2>
        <button type="button" className="bk-iconbtn" aria-label="Next month" disabled={!p.canNext} onClick={p.onNext}>
          <ChevronRight />
        </button>
      </div>

      <div className="bk-cal__grid" role="group" aria-label={label}>
        {DOW.map((d, i) => (
          <abbr key={i} className="bk-cal__dow" title={DOW_LONG[i]}>{d}</abbr>
        ))}
        {Array.from({ length: firstDow }, (_, i) => (
          <span key={`b${i}`} aria-hidden="true" />
        ))}
        {Array.from({ length: daysIn }, (_, i) => {
          const date = toDate(p.year, p.month, i + 1);
          const count = p.counts.get(date) ?? 0;
          const selected = date === p.selected;
          return (
            <button
              key={date}
              type="button"
              className={'bk-cal__day' + (selected ? ' is-selected' : '') + (count ? ' has-slots' : '')}
              disabled={!count}
              aria-pressed={selected}
              aria-label={`${formatDateLong(date)}, ${count ? `${count} times open` : 'no times'}`}
              onClick={() => p.onSelect(date)}
            >
              {i + 1}
              <span className="bk-cal__dot" aria-hidden="true" />
            </button>
          );
        })}
      </div>
      <p className="bk-hint">Days with a dot have open times.</p>
    </div>
  );
}
