// Tests for the S2 `Calendar` component (`web/src/components/booking/Calendar.tsx`),
// written against the interfaces in docs/plans/issue-94.md.
//
// Covers the plan's AC2 (keyboard-operable day/month buttons and the dot never being the
// only sign a day has times) and the accessibility half of AC1: each day is a real
// `<button>` whose accessible name says "<day>, <n> times open" or "<day>, no times",
// days without open times are disabled, the dot is `aria-hidden`, and a visible hint
// ("Days with a dot have open times.") repeats the signal. Prev/next are labelled
// "Previous month" / "Next month" and disabled past the window.
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { Calendar } from "./Calendar";

/** A month with exactly one open day (2026-12-01) and a handful of closed days. */
function renderCalendar(overrides: Partial<Parameters<typeof Calendar>[0]> = {}) {
  const props = {
    year: 2026,
    month: 11, // 0-based: December
    counts: new Map([["2026-12-01", 2]]),
    selected: null,
    canPrev: true,
    canNext: true,
    onPrev: vi.fn(),
    onNext: vi.fn(),
    onSelect: vi.fn(),
    ...overrides,
  };
  const view = render(<Calendar {...props} />);
  return { ...view, props };
}

describe("Calendar", () => {
  it("AC2 renders a month label and labelled previous/next month buttons", () => {
    renderCalendar();

    expect(screen.getByText(/December/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Previous month" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Next month" })).toBeInTheDocument();
  });

  it("AC2 every day and month control is a keyboard-operable button", () => {
    renderCalendar();

    const buttons = screen.getAllByRole("button");
    for (const button of buttons) {
      expect(button.tagName).toBe("BUTTON");
      expect(button).toHaveAttribute("type", "button");
    }
    // The month grid and the prev/next controls are all buttons (no non-button cells).
    expect(buttons.length).toBeGreaterThan(2);
  });

  it("AC2 open days carry the '<day>, <n> times open' name; the dot is aria-hidden", () => {
    renderCalendar();

    const openDay = screen.getByRole("button", { name: /2 times open/ });
    expect(openDay).not.toBeDisabled();
    // The dot is never announced separately — it is a hidden decorative span.
    expect(openDay.querySelector("span[aria-hidden='true']")).not.toBeNull();
  });

  it("AC2 days without open times are disabled and named '<day>, no times'", () => {
    renderCalendar();

    const closedDays = screen.getAllByRole("button", { name: /no times/ });
    expect(closedDays.length).toBeGreaterThan(0);
    for (const closed of closedDays) {
      expect(closed).toBeDisabled();
    }
  });

  it("AC2 the hint repeats the dot's meaning in text", () => {
    renderCalendar();

    expect(screen.getByText("Days with a dot have open times.")).toBeInTheDocument();
  });

  it("AC2 clicking prev/next calls the month callbacks", async () => {
    const user = userEvent.setup();
    const { props } = renderCalendar();

    await user.click(screen.getByRole("button", { name: "Previous month" }));
    await user.click(screen.getByRole("button", { name: "Next month" }));

    expect(props.onPrev).toHaveBeenCalledOnce();
    expect(props.onNext).toHaveBeenCalledOnce();
  });

  it("AC2 prev/next are disabled when the window edges are reached", () => {
    renderCalendar({ canPrev: false, canNext: false });

    expect(screen.getByRole("button", { name: "Previous month" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next month" })).toBeDisabled();
  });

  it("AC2 selecting a day reports its YYYY-MM-DD key (mouse)", async () => {
    const user = userEvent.setup();
    const { props } = renderCalendar();

    await user.click(screen.getByRole("button", { name: /2 times open/ }));

    expect(props.onSelect).toHaveBeenCalledWith("2026-12-01");
  });

  it("AC2 selecting a day reports its YYYY-MM-DD key (Enter keyboard)", async () => {
    const user = userEvent.setup();
    const { props } = renderCalendar();

    const openDay = screen.getByRole("button", { name: /2 times open/ });
    openDay.focus();
    await user.keyboard("{Enter}");

    expect(props.onSelect).toHaveBeenCalledWith("2026-12-01");
  });

  it("AC2 selecting a day reports its YYYY-MM-DD key (Space keyboard)", async () => {
    const user = userEvent.setup();
    const { props } = renderCalendar();

    const openDay = screen.getByRole("button", { name: /2 times open/ });
    openDay.focus();
    await user.keyboard(" ");

    expect(props.onSelect).toHaveBeenCalledWith("2026-12-01");
  });

  it("renders the day number as the cell's visible label", () => {
    renderCalendar();

    const openDay = screen.getByRole("button", { name: /2 times open/ });
    expect(within(openDay).getByText("1")).toBeInTheDocument();
  });
});