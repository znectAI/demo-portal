import type { ReactNode } from "react";

/**
 * The centred-card shell shared by the owner and privacy screens (issue #94,
 * AC6): one `<h1>` (the screen title), an optional back control, and the screen's
 * own content, all in the booking-kit colours.
 */
export function PageShell(props: { title: string; back?: ReactNode; children: ReactNode }): JSX.Element {
  return (
    <div className="bk-page">
      <div className="bk-container bk-shell">
        <main className="bk-card bk-shell__card">
          {props.back}
          <h1 className="bk-h2 bk-shell__title">{props.title}</h1>
          {props.children}
        </main>
      </div>
    </div>
  );
}