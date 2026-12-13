/// <reference types="vite/client" />
// Regression guard for the #94 review finding: the calendar day buttons must meet
// NFR-6's 44 × 44 px minimum at 360 px. The original rule gave the day cells
// `min-height: 44px` but no `min-width`, so inside the 7-column grid a 360 px
// viewport squeezed each cell to ~38 px wide. jsdom has no layout engine (its
// `getBoundingClientRect` is always 0 × 0), so the contract is asserted on the
// stylesheet text instead: the day rule demands 44 px in both axes, and the phone
// media query packs the grid so seven 44 px columns (308 px) fit with no sideways
// scroll.
import { describe, expect, it } from "vitest";

import css from "./booking.css?raw";

/** The `{ … }` block whose opening brace is at `openIndex`. */
function blockAt(source: string, openIndex: number): string {
  let depth = 0;
  for (let i = openIndex; i < source.length; i += 1) {
    const ch = source[i];
    if (ch === "{") depth += 1;
    else if (ch === "}") {
      depth -= 1;
      if (depth === 0) return source.slice(openIndex, i + 1);
    }
  }
  return "";
}

describe("booking.css calendar touch targets (NFR-6)", () => {
  it("each day button requires a 44px minimum in both axes, not height alone", () => {
    const open = css.indexOf(".bk-cal__day {");
    expect(open).toBeGreaterThanOrEqual(0);
    const dayRule = blockAt(css, open);
    expect(dayRule).toContain("min-width: 44px");
    expect(dayRule).toContain("min-height: 44px");
  });

  it("the phone grid packs seven 44px columns inside the card with no sideways scroll", () => {
    const mediaAt = css.indexOf("@media (max-width: 640px)");
    expect(mediaAt).toBeGreaterThanOrEqual(0);
    const open = css.indexOf("{", mediaAt);
    const phoneRule = blockAt(css, open);

    // Seven 44px cells need 308px; the phone card is ~294px with the desktop 4px
    // gaps, so the phone rule trims the card's side padding and drops the gaps.
    expect(phoneRule).toContain(".bk-main { padding: 20px 12px; }");
    expect(phoneRule).toContain(".bk-cal__grid { gap: 0; }");
  });
});