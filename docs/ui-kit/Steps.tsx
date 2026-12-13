import type { FormEvent, ReactNode } from 'react';
import { CheckIcon } from './Icons';
import { formatRange, formatTime, reminderOptions, reminderSummary, telHref } from './format';
import type { BusinessInfo, FieldName, ReminderOption, Slot } from './types';

export type Step = 'time' | 'details' | 'review' | 'done';

export function StepIndicator({ step }: { step: Step }) {
  const steps: { key: Step; label: string }[] = [
    { key: 'time', label: 'Time' },
    { key: 'details', label: 'Details' },
    { key: 'review', label: 'Confirm' },
  ];
  const current = steps.findIndex((s) => s.key === step);
  return (
    <ol className="bk-steps" aria-label="Booking steps">
      {steps.map((s, i) => (
        <li
          key={s.key}
          className={'bk-steps__item' + (i <= current ? ' is-reached' : '') + (i === current ? ' is-current' : '')}
          aria-current={i === current ? 'step' : undefined}
        >
          <span className="bk-steps__num">{i + 1}</span>
          {s.label}
        </li>
      ))}
    </ol>
  );
}

export function TimeSlots(props: {
  slots: Slot[];
  selected: string | null;
  timeZone: string;
  onSelect: (slot: Slot) => void;
}) {
  return (
    <div className="bk-slots">
      {props.slots.map((s) => {
        const sel = s.start === props.selected;
        return (
          <button
            key={s.start}
            type="button"
            className={'bk-slot' + (sel ? ' is-selected' : '')}
            aria-pressed={sel}
            onClick={() => props.onSelect(s)}
          >
            {formatTime(s.start, props.timeZone)}
          </button>
        );
      })}
    </div>
  );
}

export interface DetailsValues {
  name: string;
  email: string;
  phone: string;
  note: string;
  reminder: ReminderOption;
}

export function DetailsForm(props: {
  values: DetailsValues;
  errors: Partial<Record<FieldName, string>>;
  onChange: (patch: Partial<DetailsValues>) => void;
  onBack: () => void;
  onSubmit: () => void;
}) {
  const { values: v, errors: e, onChange } = props;
  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    props.onSubmit();
  };
  return (
    <form className="bk-form" onSubmit={submit} noValidate>
      <h2 className="bk-h2">Your details</h2>
      <div className="bk-form__row">
        <Field id="bk-name" label="Full name" error={e.name}>
          <input id="bk-name" className="bk-input" autoComplete="name" maxLength={100} value={v.name}
            aria-invalid={!!e.name} aria-describedby={e.name ? 'bk-name-err' : undefined}
            onChange={(x) => onChange({ name: x.target.value })} />
        </Field>
        <Field id="bk-email" label="Email" error={e.email}>
          <input id="bk-email" className="bk-input" type="email" autoComplete="email" value={v.email}
            aria-invalid={!!e.email} aria-describedby={e.email ? 'bk-email-err' : undefined}
            onChange={(x) => onChange({ email: x.target.value })} />
        </Field>
      </div>
      <Field id="bk-phone" label="Phone" optional="Optional" error={e.phone}>
        <input id="bk-phone" className="bk-input bk-input--short" type="tel" autoComplete="tel" value={v.phone}
          onChange={(x) => onChange({ phone: x.target.value })} />
      </Field>
      <Field id="bk-note" label="Note" optional="Optional. Please don't include health or other sensitive details." error={e.note}>
        <textarea id="bk-note" className="bk-input bk-textarea" rows={3} maxLength={500} value={v.note}
          onChange={(x) => onChange({ note: x.target.value.slice(0, 500) })} />
        <span className="bk-count">{v.note.length} / 500</span>
      </Field>
      <fieldset className="bk-fieldset">
        <legend className="bk-label">Email reminder</legend>
        <div className="bk-pills">
          {reminderOptions.map((o) => (
            <button key={o.value} type="button" className={'bk-pill' + (v.reminder === o.value ? ' is-selected' : '')}
              aria-pressed={v.reminder === o.value} onClick={() => onChange({ reminder: o.value })}>
              {o.label}
            </button>
          ))}
        </div>
      </fieldset>
      <div className="bk-actions">
        <button type="button" className="bk-btn bk-btn--ghost" onClick={props.onBack}>Back</button>
        <button type="submit" className="bk-btn bk-btn--primary">Review booking</button>
      </div>
    </form>
  );
}

function Field(props: { id: string; label: string; optional?: string; error?: string; children: ReactNode }) {
  return (
    <div className="bk-field">
      <label className="bk-label" htmlFor={props.id}>
        {props.label} {props.optional && <span className="bk-label__opt">{props.optional}</span>}
      </label>
      {props.children}
      {props.error && <span id={`${props.id}-err`} className="bk-error">{props.error}</span>}
    </div>
  );
}

export function ReviewStep(props: {
  dateText: string;
  timeText: string;
  values: DetailsValues;
  privacyUrl: string;
  captcha: ReactNode;
  submitting: boolean;
  onBack: () => void;
  onConfirm: () => void;
}) {
  const v = props.values;
  return (
    <section className="bk-section">
      <h2 className="bk-h2">Check and confirm</h2>
      <dl className="bk-review">
        <dt>When</dt><dd className="bk-strong">{props.dateText}, {props.timeText}</dd>
        <dt>Name</dt><dd>{v.name.trim()}</dd>
        <dt>Email</dt><dd>{v.email.trim()}</dd>
        <dt>Phone</dt><dd>{v.phone.trim() || '—'}</dd>
        {v.note.trim() && (<><dt>Note</dt><dd className="bk-prewrap">{v.note.trim()}</dd></>)}
        <dt>Reminder</dt><dd>{reminderSummary(v.reminder)}</dd>
      </dl>
      {props.captcha}
      <p className="bk-hint">
        By confirming, you agree to how we handle your details in our <a href={props.privacyUrl}>privacy notice</a>.
      </p>
      <div className="bk-actions">
        <button type="button" className="bk-btn bk-btn--ghost" onClick={props.onBack} disabled={props.submitting}>Edit details</button>
        <button type="button" className="bk-btn bk-btn--primary" onClick={props.onConfirm} disabled={props.submitting} aria-busy={props.submitting}>
          {props.submitting ? 'Booking…' : 'Confirm booking'}
        </button>
      </div>
    </section>
  );
}

export function Confirmation(props: {
  dateText: string;
  timeText: string;
  reference: string;
  email: string;
  reminder: ReminderOption;
  phone: string;
  onAgain: () => void;
}) {
  const reminderLine = props.reminder === 'none'
    ? ''
    : ` We'll email a reminder ${reminderOptions.find((o) => o.value === props.reminder)!.label}.`;
  return (
    <section className="bk-section bk-done" aria-live="polite">
      <div className="bk-done__icon"><CheckIcon /></div>
      <h2 className="bk-done__title">You're booked.</h2>
      <p className="bk-done__when">{props.dateText} · {props.timeText}</p>
      <p className="bk-muted">Reference <span className="bk-ref">{props.reference}</span></p>
      <p className="bk-muted">A confirmation is on its way to {props.email}.{reminderLine}</p>
      <p className="bk-notice">
        Need to cancel or change? Call <a href={telHref(props.phone)}>{props.phone}</a> — changes can't be made online.
      </p>
      <div>
        <button type="button" className="bk-btn bk-btn--ghost" onClick={props.onAgain}>Book another time</button>
      </div>
    </section>
  );
}

export function SummaryCard(props: {
  business: BusinessInfo;
  dateText: string | null;
  slot: Slot | null;
  reminder: ReminderOption;
}) {
  const b = props.business;
  return (
    <aside className="bk-aside">
      <div className="bk-card bk-summary">
        <h2 className="bk-eyebrow">Your appointment</h2>
        <div>
          <div className="bk-summary__date">{props.slot && props.dateText ? props.dateText : 'Choose a time'}</div>
          <div className="bk-muted">
            {props.slot ? formatRange(props.slot.start, props.slot.end, b.timeZone) : 'Pick a day and time to see it here.'}
          </div>
        </div>
        <div className="bk-rule" />
        <dl className="bk-summary__list">
          <div><dt>Length</dt><dd>{b.slotMinutes} minutes</dd></div>
          {b.address && <div><dt>Where</dt><dd>{b.address}</dd></div>}
          <div><dt>Reminder</dt><dd>{reminderSummary(props.reminder)}</dd></div>
          <div><dt>Payment</dt><dd>None needed</dd></div>
        </dl>
      </div>
      <div className="bk-aside__notes">
        <p>To cancel or reschedule, call us — the portal confirms bookings only.</p>
        <p><a href={b.privacyUrl}>Privacy notice</a></p>
      </div>
    </aside>
  );
}
