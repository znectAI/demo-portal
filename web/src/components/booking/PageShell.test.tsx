// Tests for the S2 `PageShell` component (`web/src/components/booking/PageShell.tsx`),
// written against the interfaces in docs/plans/issue-94.md.
//
// Covers the shared shell AC6 introduces for the owner and privacy screens: a centred card
// with exactly one `<h1>` (the screen title), the screen's own content, and an optional
// back control. The one-`<h1>` contract is what every P5/O1/O2/O3 screen asserts.
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { PageShell } from "./PageShell";

describe("PageShell", () => {
  it("AC6 renders the title as the single h1 inside a main region", () => {
    render(
      <PageShell title="Privacy notice">
        <p>We use your details only for the appointment.</p>
      </PageShell>,
    );

    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]).toHaveTextContent("Privacy notice");

    const main = screen.getByRole("main");
    expect(within(main).getByText(/we use your details only for the appointment/i)).toBeInTheDocument();
    expect(main.contains(headings[0])).toBe(true);
  });

  it("AC6 renders an optional back control", () => {
    render(
      <PageShell title="Privacy notice" back={<a href="/">‹ Back</a>}>
        <p>content</p>
      </PageShell>,
    );

    expect(screen.getByRole("link", { name: /back/i })).toHaveAttribute("href", "/");
  });

  it("AC6 omits the back control when none is given", () => {
    render(
      <PageShell title="Owner login">
        <p>content</p>
      </PageShell>,
    );

    expect(screen.queryByRole("link", { name: /back/i })).not.toBeInTheDocument();
  });
});