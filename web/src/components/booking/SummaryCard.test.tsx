// Tests for the S2 `SummaryCard` component (`web/src/components/booking/SummaryCard.tsx`),
// written against the interfaces in docs/plans/issue-94.md.
//
// Covers AC4: the card titled "Your appointment" shows the chosen slot's label and a
// Reminder row, replacing the bare slot-label line above the P2/P3 forms.
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { SummaryCard } from "./SummaryCard";

describe("SummaryCard", () => {
  it("AC4 shows 'Your appointment' with the slot label and the reminder", () => {
    render(<SummaryCard slotLabel="Tuesday 1 December, 09:00" reminderLabel="15 minutes before" />);

    expect(screen.getByText("Your appointment")).toBeInTheDocument();
    expect(screen.getByText("Tuesday 1 December, 09:00")).toBeInTheDocument();
    expect(screen.getByText("Reminder")).toBeInTheDocument();
    expect(screen.getByText("15 minutes before")).toBeInTheDocument();
  });

  it("AC4 shows a different reminder label and slot label unchanged", () => {
    render(<SummaryCard slotLabel="Friday 25 December, 11:00" reminderLabel="No reminder" />);

    expect(screen.getByText("Friday 25 December, 11:00")).toBeInTheDocument();
    expect(screen.getByText("No reminder")).toBeInTheDocument();
  });
});