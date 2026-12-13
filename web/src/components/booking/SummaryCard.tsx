/**
 * The P2/P3 "Your appointment" summary card (issue #94): the chosen slot's label
 * and the chosen reminder, replacing the bare slot-label line above the form
 * (AC4).
 */
export function SummaryCard(props: { slotLabel: string; reminderLabel: string }): JSX.Element {
  return (
    <section className="bk-card bk-summary">
      <h2 className="bk-h2">Your appointment</h2>
      <p className="bk-summary__date">{props.slotLabel}</p>
      <dl className="bk-summary__list">
        <div>
          <dt>Reminder</dt>
          <dd>{props.reminderLabel}</dd>
        </div>
      </dl>
    </section>
  );
}