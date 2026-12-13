import { useCallback, useEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { Calendar } from './Calendar';
import { Header } from './Header';
import { Confirmation, DetailsForm, ReviewStep, StepIndicator, SummaryCard, TimeSlots } from './Steps';
import type { DetailsValues, Step } from './Steps';
import { formatDateLong, formatRange, parseDate, telHref, todayIn, addDays } from './format';
import type { BookingApi, BusinessInfo, DayAvailability, FieldName, Slot } from './types';

export interface BookingPageProps {
  business: BusinessInfo;
  api: BookingApi;
  /**
   * Renders the CAPTCHA widget (R-SEC-5). Call setToken when it passes.
   * Omit it in development to show a placeholder box.
   */
  renderCaptcha?: (setToken: (token: string | undefined) => void) => ReactNode;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const emptyDetails: DetailsValues = { name: '', email: '', phone: '', note: '', reminder: '15m' };

/** R-AC-6 */
function validate(v: DetailsValues): Partial<Record<FieldName, string>> {
  const e: Partial<Record<FieldName, string>> = {};
  const n = v.name.trim().length;
  if (n < 2 || n > 100) e.name = 'Enter your name (2–100 characters).';
  if (!EMAIL_RE.test(v.email.trim())) e.email = 'Enter a valid email address.';
  if (v.note.length > 500) e.note = 'Keep the note to 500 characters.';
  return e;
}

export function BookingPage({ business, api, renderCaptcha }: BookingPageProps) {
  const tz = business.timeZone;
  const [step, setStep] = useState<Step>('time');
  const [days, setDays] = useState<DayAvailability[] | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [date, setDate] = useState<string | null>(null);
  const [slot, setSlot] = useState<Slot | null>(null);
  const [monthOffset, setMonthOffset] = useState(0);
  const [details, setDetails] = useState<DetailsValues>(emptyDetails);
  const [errors, setErrors] = useState<Partial<Record<FieldName, string>>>({});
  const [banner, setBanner] = useState<ReactNode>(null);
  const [captchaToken, setCaptchaToken] = useState<string | undefined>();
  const [submitting, setSubmitting] = useState(false);
  const [reference, setReference] = useState('');

  const load = useCallback(async () => {
    setLoadError(false);
    try {
      const d = await api.getAvailability();
      setDays(d);
      return d;
    } catch {
      setLoadError(true);
      return null;
    }
  }, [api]);

  useEffect(() => {
    load().then((d) => {
      const first = d?.find((x) => x.slots.length);
      if (first) setDate((cur) => cur ?? first.date);
    });
  }, [load]);

  const counts = useMemo(() => new Map((days ?? []).map((d) => [d.date, d.slots.length])), [days]);
  const anySlots = (days ?? []).some((d) => d.slots.length > 0);

  const today = todayIn(tz);
  const t0 = parseDate(today);
  const last = parseDate(addDays(today, 30));
  const maxOffset = (last.y - t0.y) * 12 + (last.m - t0.m);
  const shown = new Date(Date.UTC(t0.y, t0.m + monthOffset, 1));

  const daySlots = days?.find((d) => d.date === date)?.slots ?? [];
  const dateText = date ? formatDateLong(date) : '';
  const timeText = slot ? formatRange(slot.start, slot.end, tz) : '';
  const phoneLink = <a href={telHref(business.phone)}>{business.phone}</a>;

  const goReview = () => {
    const e = validate(details);
    setErrors(e);
    if (Object.keys(e).length === 0) {
      setBanner(null);
      setStep('review');
    }
  };

  const confirm = async () => {
    if (!slot) return;
    if (renderCaptcha && !captchaToken) {
      setBanner('Please complete the verification check first.');
      return;
    }
    setSubmitting(true);
    setBanner(null);
    try {
      const r = await api.book({
        slotStart: slot.start,
        name: details.name.trim(),
        email: details.email.trim(),
        phone: details.phone.trim() || undefined,
        note: details.note.trim() || undefined,
        reminder: details.reminder,
        captchaToken,
      });
      if (r.ok) {
        setReference(r.reference);
        setStep('done');
        return;
      }
      switch (r.error) {
        case 'slot_taken': // R-USE-5: refresh the times, keep the details
          setSlot(null);
          await load();
          setStep('time');
          setBanner('Sorry, someone just booked that time. Please pick another — your details are kept.');
          break;
        case 'limit_reached':
          setBanner(<>You already have 2 upcoming appointments. To book another, please call {phoneLink}.</>);
          break;
        case 'rate_limited':
          setBanner(<>Too many attempts. Please try again later, or call {phoneLink}.</>);
          break;
        case 'captcha_failed':
          setCaptchaToken(undefined);
          setBanner('The verification check failed. Please try it again.');
          break;
        case 'validation':
          setErrors(r.fieldErrors ?? {});
          setStep('details');
          break;
        default:
          setBanner(<>Something went wrong. Please try again, or call {phoneLink}.</>);
      }
    } catch {
      setBanner(<>We couldn't reach the booking service. Please try again, or call {phoneLink}.</>);
    } finally {
      setSubmitting(false);
    }
  };

  const reset = () => {
    setStep('time');
    setSlot(null);
    setDetails((d) => ({ ...d, note: '' }));
    setReference('');
    setCaptchaToken(undefined);
    setBanner(null);
    load();
  };

  return (
    <div className="bk-page">
      <div className="bk-container">
        <Header business={business} />

        <div className="bk-layout">
          <main className="bk-card bk-main">
            {step !== 'done' && <StepIndicator step={step} />}
            {banner && <div className="bk-banner" role="alert">{banner}</div>}

            {step === 'time' && (
              <section className="bk-section">
                {loadError ? (
                  <p className="bk-notice">
                    We couldn't load the available times. <button type="button" className="bk-linkbtn" onClick={() => load()}>Try again</button> or call {phoneLink}.
                  </p>
                ) : days === null ? (
                  <p className="bk-muted" aria-live="polite">Loading available times…</p>
                ) : !anySlots ? (
                  // R-AC-11
                  <p className="bk-notice">There are no open times in the next 30 days. Please call {phoneLink} to book.</p>
                ) : (
                  <div className="bk-picker">
                    <Calendar
                      year={shown.getUTCFullYear()}
                      month={shown.getUTCMonth()}
                      counts={counts}
                      selected={date}
                      canPrev={monthOffset > 0}
                      canNext={monthOffset < maxOffset}
                      onPrev={() => setMonthOffset((m) => Math.max(0, m - 1))}
                      onNext={() => setMonthOffset((m) => Math.min(maxOffset, m + 1))}
                      onSelect={(d) => { setDate(d); setSlot(null); }}
                    />
                    <div className="bk-picker__times">
                      <h3 className="bk-picker__day">{dateText}</h3>
                      {daySlots.length ? (
                        <TimeSlots slots={daySlots} selected={slot?.start ?? null} timeZone={tz} onSelect={setSlot} />
                      ) : (
                        <p className="bk-notice">No times left on this day. Try another day, or call {phoneLink}.</p>
                      )}
                      <p className="bk-hint">Times run from 2 hours from now up to 30 days ahead.</p>
                    </div>
                  </div>
                )}
                <div className="bk-actions bk-actions--end">
                  <button type="button" className="bk-btn bk-btn--primary" disabled={!slot} onClick={() => { setBanner(null); setStep('details'); }}>
                    Continue
                  </button>
                </div>
              </section>
            )}

            {step === 'details' && (
              <DetailsForm
                values={details}
                errors={errors}
                onChange={(p) => setDetails((d) => ({ ...d, ...p }))}
                onBack={() => setStep('time')}
                onSubmit={goReview}
              />
            )}

            {step === 'review' && (
              <ReviewStep
                dateText={dateText}
                timeText={timeText}
                values={details}
                privacyUrl={business.privacyUrl}
                captcha={renderCaptcha ? renderCaptcha(setCaptchaToken) : <div className="bk-captcha">[Verification check]</div>}
                submitting={submitting}
                onBack={() => setStep('details')}
                onConfirm={confirm}
              />
            )}

            {step === 'done' && (
              <Confirmation
                dateText={dateText}
                timeText={timeText}
                reference={reference}
                email={details.email.trim()}
                reminder={details.reminder}
                phone={business.phone}
                onAgain={reset}
              />
            )}
          </main>

          <SummaryCard business={business} dateText={dateText} slot={slot} reminder={details.reminder} />
        </div>
      </div>
    </div>
  );
}
