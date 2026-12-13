// Tests for the S2 `HeaderBand` and `StepIndicator` components
// (`web/src/components/booking/HeaderBand.tsx`), written against the interfaces in
// docs/plans/issue-94.md.
//
// Covers AC3 (the P1–P4 header band shows the screen title, and P1–P3 show the
// Time/Details/Confirm steps) and AC7's header-band half (the band holds only the title
// and the steps — no business name, phone or logo, and no links or images).
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { HeaderBand } from "./HeaderBand";

describe("HeaderBand", () => {
  it("AC3 renders the screen title as the single h1", () => {
    render(<HeaderBand title="Book an appointment" step="time" />);

    const headings = screen.getAllByRole("heading", { level: 1 });
    expect(headings).toHaveLength(1);
    expect(headings[0]).toHaveTextContent("Book an appointment");
  });

  it.each([
    ["time", 0, "Time"],
    ["details", 1, "Details"],
    ["review", 2, "Confirm"],
  ] as const)("AC3 step %s marks %s as the current step", (step, index, label) => {
    render(<HeaderBand title="Book an appointment" step={step} />);

    const list = screen.getByRole("list", { name: "Booking steps" });
    const items = within(list).getAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("Time");
    expect(items[1]).toHaveTextContent("Details");
    expect(items[2]).toHaveTextContent("Confirm");

    expect(items[index]).toHaveAttribute("aria-current", "step");
    expect(items[index]).toHaveTextContent(label);
    for (const [i, item] of items.entries()) {
      if (i !== index) {
        expect(item).not.toHaveAttribute("aria-current");
      }
    }
  });

  it("AC3 a step-less band (P4 done) shows no step indicator", () => {
    render(<HeaderBand title="You're booked" />);

    expect(screen.getByRole("heading", { level: 1, name: /you're booked/i })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Booking steps" })).not.toBeInTheDocument();
  });

  it("AC7 the header band holds only the title and steps", () => {
    render(<HeaderBand title="Book an appointment" step="time" />);

    // No business name / phone / logo: no images, no links, no second heading.
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });
});