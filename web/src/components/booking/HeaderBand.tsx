/**
 * The P1–P4 header band (issue #94): the screen title plus, on P1–P3, the
 * Time/Details/Confirm step indicator. The band holds only the title and the
 * steps — no business name, phone or logo (ADR-005, AC7).
 */

export type Step = "time" | "details" | "review";

const STEPS: { key: Step; label: string }[] = [
  { key: "time", label: "Time" },
  { key: "details", label: "Details" },
  { key: "review", label: "Confirm" },
];

/** The Time/Details/Confirm indicator; `aria-current="step"` marks the current one. */
export function StepIndicator(props: { step: Step }): JSX.Element {
  const currentIndex = STEPS.findIndex((step) => step.key === props.step);
  return (
    <ol className="bk-steps" aria-label="Booking steps">
      {STEPS.map((step, index) => {
        const isCurrent = step.key === props.step;
        const isReached = index < currentIndex;
        const className = [
          "bk-steps__item",
          isCurrent ? "is-current" : "",
          isReached ? "is-reached" : "",
        ]
          .filter(Boolean)
          .join(" ");
        return (
          <li key={step.key} className={className} aria-current={isCurrent ? "step" : undefined}>
            <span className="bk-steps__num" aria-hidden="true">
              {index + 1}
            </span>
            {step.label}
          </li>
        );
      })}
    </ol>
  );
}

/** The dark rounded band: a single `<h1>` title and, when a step is given, the indicator. */
export function HeaderBand(props: { title: string; step?: Step }): JSX.Element {
  return (
    <header className="bk-hero">
      <h1 className="bk-hero__title">{props.title}</h1>
      {props.step !== undefined ? <StepIndicator step={props.step} /> : null}
    </header>
  );
}